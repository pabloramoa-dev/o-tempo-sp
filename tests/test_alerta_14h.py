"""Testes da trava do monitor: risco real exige evidência, relógio e unidades."""
import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from tools.alerta_14h import CONFIG, sinais, validar, por_hora

TZ=ZoneInfo("America/Sao_Paulo")

class Alertas14h(unittest.TestCase):
    def test_cobertura_regional(self):
        self.assertEqual(len(CONFIG["cidades"]),30)
        self.assertEqual(len({r[0] for r in CONFIG["cidades"]}),30)

    def test_chuva_e_rajadas(self):
        t=datetime(2026,11,20,15,tzinfo=TZ)
        linhas={t+timedelta(hours=i):{"precipitation":12 if i<3 else 0,
             "wind_gusts_10m":65 if i==0 else 10,
             "weather_code":3,"temperature_2m":26} for i in range(24)}
        eventos=sinais(linhas)
        self.assertTrue(any(e["tipo"]=="vento" for e in eventos))
        self.assertTrue(any(e["tipo"]=="chuva" and e["unidade"]=="mm em 3h" for e in eventos))
        self.assertFalse(any(e["tipo"]=="granizo" for e in eventos))

    def test_granizo_codigo_explicito(self):
        t=datetime(2026,11,20,15,tzinfo=TZ)
        base={"precipitation":0,"wind_gusts_10m":10,"weather_code":95,"temperature_2m":26}
        self.assertFalse(any(e["tipo"]=="granizo" for e in sinais({t:base})))
        self.assertTrue(any(e["tipo"]=="granizo" for e in sinais({t:dict(base,weather_code=96)})))

    def test_acumulado_24h_somente_com_janela_completa(self):
        t=datetime(2026,11,20,15,tzinfo=TZ)
        linhas={t+timedelta(hours=i):{"precipitation":3,"wind_gusts_10m":8,
            "weather_code":3,"temperature_2m":24} for i in range(24)}
        self.assertTrue(any(e["unidade"]=="mm em 24h" for e in sinais(linhas)))

    def test_previsao_incompleta_bloqueia(self):
        agora=datetime(2026,11,20,14,tzinfo=TZ)
        p={"hourly":{"time":[],"precipitation":[],"wind_gusts_10m":[],
                       "weather_code":[],"temperature_2m":[]},
           "hourly_units":{"precipitation":"mm","wind_gusts_10m":"km/h"}}
        with self.assertRaises(ValueError):por_hora(p,agora)

    def test_relatorio_vencido_bloqueia(self):
        agora=datetime(2026,11,20,18,tzinfo=TZ)
        r={"emitido_em":(agora-timedelta(hours=3)).isoformat(),"publicar":True,
           "oficiais":{"completa":True},
           "eventos":[{"fim":(agora+timedelta(hours=1)).isoformat()}]}
        with self.assertRaises(ValueError):validar(r,agora)

    def test_sem_risco_bloqueia(self):
        agora=datetime(2026,11,20,18,tzinfo=TZ)
        r={"emitido_em":agora.isoformat(),"publicar":False,
           "oficiais":{"completa":True},"eventos":[]}
        with self.assertRaises(ValueError):validar(r,agora)


    def test_aviso_inmet_valido_publica_mesmo_sem_sinal_dos_modelos(self):
        from unittest.mock import patch
        from tools.alerta_14h import verificar
        agora = datetime(2026, 11, 23, 11, tzinfo=TZ)
        cidade = CONFIG["cidades"][0][0]
        aviso = {"id": "123456", "tipo": "temporal", "evento": "Tempestade",
                 "severidade": "Severe", "cidades": [cidade],
                 "inicio": (agora-timedelta(hours=1)).isoformat(),
                 "fim": (agora+timedelta(hours=8)).isoformat()}
        fonte = {"fontes": {"inmet": {"status": "ok", "dados": [aviso]},
                            "defesa_civil": {"status": "indisponivel"}},
                 "completa": True}
        horas = {agora+timedelta(hours=i): {
            "temperature_2m": 24, "precipitation": 0,
            "wind_gusts_10m": 10, "weather_code": 3}
            for i in range(1, 25)}
        with patch("tools.alerta_14h.fontes", return_value=fonte), \
             patch("tools.alerta_14h.fetch") as buscar, \
             patch("tools.alerta_14h.por_hora", return_value=horas):
            buscar.return_value.json.return_value = [{} for _ in CONFIG["cidades"]]
            relatorio = verificar(agora)
        self.assertTrue(relatorio["publicar"])
        self.assertEqual(relatorio["modo"], "aviso_oficial_inmet")
        self.assertEqual(relatorio["eventos"][0]["aviso_id"], "123456")
        validar(relatorio, agora)

    def test_aviso_inmet_vencido_nunca_autoriza_publicacao(self):
        from tools.alerta_14h import aviso_oficial_prioritario
        agora = datetime(2026, 11, 23, 11, tzinfo=TZ)
        aviso = {"id": "antigo", "tipo": "temporal",
                 "cidades": [CONFIG["cidades"][0][0]], "severidade": "Severe",
                 "inicio": (agora-timedelta(hours=8)).isoformat(),
                 "fim": (agora-timedelta(minutes=1)).isoformat()}
        self.assertIsNone(aviso_oficial_prioritario([aviso], agora))

    def test_abertura_plantao_sem_contador_numerico(self):
        from unittest.mock import patch
        from tools.alerta_14h_roteiro import batidas, ROTULOS
        from hyperframes.compor import cena_alerta
        for tipo, rotulo in ROTULOS.items():
            with self.subTest(tipo=tipo):
                rel = {"eventos": [{"tipo": tipo, "local": "São Paulo"}],
                       "canal": "@otemposp"}
                falas = ["Atenção, São Paulo!", "Risco previsto.", "Orientações.", "Compartilhe."]
                with patch("tools.alerta_14h_roteiro.montar", return_value=(falas, "")):
                    beats = batidas(rel)
                abertura = beats[0]
                self.assertEqual(abertura["tipo"], "alerta")
                self.assertEqual(abertura["fala"], falas[0])
                self.assertEqual(abertura["dados"]["detalhe"], rotulo.upper())
                self.assertNotIn("numero", abertura["dados"])
                html = cena_alerta({"dur": 20}, {"id": "s0-alerta", "batidas": [0]}, beats)
                self.assertIn("ALERTA DO TEMPO", html)
                self.assertIn(rotulo.upper(), html)
                self.assertNotIn("nu-dig", html)
                self.assertNotIn("data-alvo", html)
                self.assertNotIn("0!", html)

    def test_aviso_oficial_sem_modelos(self):
        from unittest.mock import patch
        from tools.alerta_14h import verificar
        agora = datetime(2026, 11, 29, 19, tzinfo=TZ)
        aviso = {"id":"1","tipo":"temporal","evento":"Tempestade","severidade":"Severe","cidades":["Cidade fora da amostra"],
                 "inicio":(agora-timedelta(hours=1)).isoformat(),"fim":(agora+timedelta(hours=6)).isoformat()}
        fonte={"fontes":{"inmet":{"dados":[aviso]}},"completa":True}
        with patch("tools.alerta_14h.fontes", return_value=fonte), patch("tools.alerta_14h.fetch",side_effect=ValueError("sem modelos")):
            rel=verificar(agora)
        self.assertTrue(rel["publicar"])
        self.assertEqual(rel["temperaturas_reais"],{})
        validar(rel,agora)

    def test_capa_alerta_sem_cidades(self):
        from hyperframes.compor import compor
        from unittest.mock import patch
        pacote={"especial_alerta":True,"cidades":[],"dur":20,"batidas":[],"cenas":[],
                "personagem":"bira","data":"2026-11-29","data_ext":"domingo, 29 de novembro",
                "formato":"eventos_fim_de_semana","hora":"PLANTÃO","demo":False,"ceu":"chuva",
                "cortes":[],"transicoes":[],"palavras":[],"boca":[],"capa_s":0,"tSiga":17,
                "data_previsao":"2026-11-29","dicas_praticas":[]}
        # Executa a composição real, com cena mínima de alerta.
        pacote["batidas"]=[{"tipo":"alerta","fala":"Atenção","legenda":"Atenção","dados":{"titulo":"ALERTA","detalhe":"CHUVA"},"ini":0,"fim":20}]
        pacote["cenas"]=[{"tipo":"alerta","id":"s0","batidas":[0],"ini":0}]
        html=compor(pacote)
        self.assertIn("ALERTA<br>DO TEMPO<br>SÃO PAULO",html)
        self.assertNotIn("MÍN <strong>",html)

    def test_defesa_civil_exclusiva(self):
        from unittest.mock import patch
        from tools.alerta_14h import ler_idap, verificar
        agora=datetime(2026,11,29,19,tzinfo=TZ)
        xml=f"""<feed xmlns:c="urn:oasis:names:tc:emergency:cap:1.2"><c:alert><c:identifier>1</c:identifier><c:sender>defesa-civil</c:sender><c:sent>{agora.isoformat()}</c:sent><c:status>Actual</c:status><c:msgType>Alert</c:msgType><c:scope>Public</c:scope><c:info><c:language>pt-BR</c:language><c:event>Alagamento</c:event><c:severity>Severe</c:severity><c:expires>{(agora+timedelta(hours=4)).isoformat()}</c:expires><c:area><c:areaDesc>Campinas - SP</c:areaDesc><c:geocode><c:valueName>IBGE</c:valueName><c:value>3509502</c:value></c:geocode></c:area></c:info></c:alert></feed>"""
        dados=ler_idap(xml,agora,{"3509502":"Campinas"})
        self.assertEqual(len(dados),1)
        self.assertEqual(dados[0]["cidades"],["Campinas"])
        self.assertEqual(ler_idap(xml.replace("Actual","Test"),agora,{"3509502":"Campinas"}),[])
        self.assertEqual(ler_idap(xml,agora,{"3509502":"Outro município"})[0]["cidades"],["Outro município"])
        self.assertEqual(ler_idap(xml,agora+timedelta(hours=5),{"3509502":"Campinas"}),[])
        fonte={"fontes":{"inmet":{"status":"indisponivel","dados":[]},"defesa_civil":{"status":"ok","dados":dados}},"completa":True}
        with patch("tools.alerta_14h.fontes",return_value=fonte), patch("tools.alerta_14h.fetch",side_effect=ValueError("sem modelos")):
            rel=verificar(agora)
        self.assertTrue(rel["publicar"])
        self.assertEqual(rel["modo"],"aviso_oficial_defesa_civil")
        validar(rel,agora)
        from tools.alerta_14h_roteiro import montar
        with patch("tools.alerta_14h_roteiro.validar"):
            falas,legenda=montar(rel)
        self.assertIn("Defesa Civil",falas[0])
        self.assertIn("Campinas",falas[1])
        self.assertIn("Fonte: Defesa Civil",legenda)


    def test_modelo_indisponivel_preserva_diagnostico_sem_publicar(self):
        from unittest.mock import patch
        import requests
        from tools.alerta_14h import verificar
        agora=datetime(2026,12,1,12,tzinfo=TZ)
        fontes={"fontes":{"inmet":{"status":"ok","dados":[]},"defesa_civil":{"status":"ok","dados":[]}},"completa":True}
        with patch("tools.alerta_14h.fontes",return_value=fontes), patch("tools.alerta_14h._verificar_modelos",side_effect=requests.ConnectionError("simulado")):
            rel=verificar(agora)
        self.assertFalse(rel["publicar"])
        self.assertEqual(rel["modo"],"consulta_inconclusiva")
        self.assertEqual(rel["oficiais"],fontes)
        self.assertEqual(rel["eventos"],[])

    def test_fetch_repite_http_503(self):
        from unittest.mock import patch, Mock
        import requests
        from tools.alerta_14h import fetch
        falha=Mock(status_code=503)
        falha.raise_for_status.side_effect=requests.HTTPError("503",response=falha)
        ok=Mock(url="https://api.open-meteo.com/v1/forecast")
        with patch("tools.alerta_14h.requests.get",side_effect=[falha,ok]) as get, patch("time.sleep"):
            self.assertIs(fetch(ok.url),ok)
        self.assertEqual(get.call_count,2)

    def test_boletim_estadual_valido_sem_inventar_gravidade(self):
        from tools.alerta_14h import ler_boletim_estadual_sp
        agora=datetime(2026,12,1,12,tzinfo=TZ)
        texto=("<p>A Defesa Civil do Estado de São Paulo renova o alerta para o risco de chuvas persistentes.</p>"
               "<p>Marília, Bauru, Araraquara, Campinas, Vale do Paraíba, Litoral Norte e Serra da Mantiqueira.</p>"
               "<p>O solo está saturado, com risco de alagamentos e deslizamentos.</p>"
               "<p>De 28/11/2026</p><p>Até 01/12/2026</p>")
        a=ler_boletim_estadual_sp(texto,agora)
        self.assertEqual(len(a),1)
        self.assertEqual(a[0]["fonte"],"Defesa Civil")
        self.assertEqual(a[0]["abrangencia"],"regional_estadual")
        self.assertIsNone(a[0]["severidade"])
        self.assertEqual(ler_boletim_estadual_sp(texto,agora+timedelta(days=1)),[])
        self.assertEqual(ler_boletim_estadual_sp(texto.replace("renova o alerta","cancela o alerta"),agora),[])

    def test_alerta_amplo_identifica_cidades_sem_inventar(self):
        from padrao_alertas import montar
        agora=datetime(2026,12,1,12,tzinfo=TZ)
        cidades=["Campinas","Santos","Bauru","Marília","Taubaté","São José dos Campos"]+["Município "+str(i) for i in range(30)]
        aviso=dict(evento="Chuvas intensas",tipo="chuva",fonte="INMET",severidade="Severe",
                   cidades=cidades+["Campinas"],inicio=agora.isoformat(),
                   fim=(agora+timedelta(hours=4)).isoformat(),descricao="30 a 60 mm/h")
        beats,legenda,lista=montar([aviso], "São Paulo", "@otemposp", agora, TZ)
        # Política atual: acima de dez cidades, narrar o total deduplicado e as
        # três mais conhecidas; preservar todos os nomes na legenda e lista.
        exemplos=[b for b in beats if b["dados"]["titulo"]!="ORIENTAÇÕES"]
        self.assertTrue(exemplos)
        self.assertEqual(len(beats),3)
        self.assertIn("para 36 cidades",beats[0]["fala"])
        self.assertNotIn("e mais",beats[0]["fala"])
        self.assertIn("laranja",beats[0]["fala"])
        self.assertIn("Campinas",beats[0]["fala"])      # 27/12/2026: a fala cita 3 cidades conhecidas
        self.assertIn("São José dos Campos",legenda+lista)
        for c in cidades:
            self.assertIn(c,legenda+lista)
        self.assertIn("Santos",beats[0]["fala"])
        self.assertNotIn("36 municípios"," ".join(b["fala"] for b in exemplos))
        self.assertLessEqual(len(legenda),2200)
        self.assertEqual(beats[-1]["fala"].count("um, nove, nove"),1)
        self.assertIn("199",beats[-1]["dados"]["detalhe"])
        self.assertIn("Município 29",lista)

    def test_story_recupera_container_sem_duplicar_reel(self):
        from tools.publicar_alerta_14h import publicar_midias
        from unittest.mock import Mock
        rec={"REELS":"reel", "STORIES_container":"antigo"}
        get=Mock(side_effect=[{"status_code":"ERROR"},{"status_code":"FINISHED"}])
        post=Mock(return_value={"id":"novo_story"})
        criar=Mock(return_value="novo")
        publicar_midias(rec,lambda:None,get,post,criar,"conta",espera=lambda _:None,story_urls=["story"])
        self.assertEqual(rec["REELS"],"reel")
        self.assertEqual(rec["STORIES"],"novo_story")
        criar.assert_called_once_with("STORIES","story","STORIES")
        post.assert_called_once_with("conta/media_publish",{"creation_id":"novo"})
        self.assertEqual(rec["STORIES_rejeitados"][0]["id"],"antigo")

    def test_story_fatal_com_publicacao_confirmada_nao_repete(self):
        from tools.publicar_alerta_14h import publicar_midias
        from unittest.mock import Mock
        rec={"REELS":"reel","STORIES_container":"story"}
        get=Mock(side_effect=[{"status_code":"FINISHED"},{"status_code":"PUBLISHED"}])
        post=Mock(side_effect=RuntimeError("Meta: Fatal"))
        criar=Mock()
        publicar_midias(rec,lambda:None,get,post,criar,"conta",espera=lambda _:None)
        self.assertTrue(rec["STORIES"])
        criar.assert_not_called()
        post.assert_called_once()

    def test_plano_story_preserva_duracao(self):
        from tools.preparar_story_alerta import plano
        for dur in (30,61.5,120,179):
            partes=plano(dur)
            self.assertAlmostEqual(sum(p[1] for p in partes),dur)
            self.assertTrue(all(p[1]/p[2]<=59.000001 and p[2]<=1.05 for p in partes))


class AvisoEstadual(unittest.TestCase):
    """22/12/2026: "SÃO PAULO/SP" da Defesa Civil estadual é o estado, não a capital."""
    MUN={"1":"São Paulo","2":"Suzano","3":"Ribeirão Pires","4":"Mogi das Cruzes","5":"Luís Antônio","6":"São Carlos","7":"Socorro"}

    def cap(self,texto,remetente="Defesa Civil Estadual De São Paulo",fim="2026-12-22T23:30:00-03:00"):
        return f"""<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2"><identifier>1/2026</identifier><sender>CENAD</sender>
        <sent>2026-12-22T14:03:57-03:00</sent><status>Actual</status><msgType>Alert</msgType><scope>Public</scope><info>
        <language>pt-BR</language><event>CHUVAS INTENSAS</event><severity>Extreme</severity><onset>2026-12-22T14:03:57-03:00</onset>
        <expires>{fim}</expires><senderName>{remetente}</senderName><description>{texto}</description>
        <area><areaDesc>SÃO PAULO/SP</areaDesc></area></info></alert>""".encode()

    def cidades(self,*a,**k):
        from datetime import datetime
        from tools.alerta_14h import TZ, ler_idap
        r=ler_idap(self.cap(*a,**k),datetime(2026,12,22,14,40,tzinfo=TZ),self.MUN)
        return r[0]["cidades"] if r else None

    def test_cidades_vem_do_texto(self):
        self.assertEqual(self.cidades("Chuva entre a região de Suzano e Ribeirão Pires, se espalhando por Mogi das Cruzes."),
                         ["Mogi das Cruzes","Ribeirão Pires","Suzano"])
        self.assertEqual(self.cidades("Chuva forte em Luis Antônio. Avançando para São Carlos."),["Luís Antônio","São Carlos"])

    def test_capital_so_quando_citada(self):
        self.assertEqual(self.cidades("Chuva isolada se espalhando pela Capital e RMSP."),["São Paulo"])
        self.assertIsNone(self.cidades("Chuva forte. Peça socorro ao 193."))
        self.assertEqual(self.cidades("Chuva forte.",remetente="Defesa Civil Municipal De São Paulo"),["São Paulo"])

    def test_aviso_quase_vencendo_nao_entra(self):
        from datetime import datetime
        from tools.alerta_14h import TZ, aviso_oficial_prioritario
        base={"tipo":"chuva","cidades":["Suzano"],"inicio":"2026-12-22T12:00:00-03:00","severidade":"Extreme"}
        curto=dict(base,id="a",fim="2026-12-22T14:00:00-03:00"); longo=dict(base,id="b",fim="2026-12-22T15:20:00-03:00")
        agora=datetime(2026,12,22,13,41,tzinfo=TZ)
        self.assertEqual(aviso_oficial_prioritario([curto,longo],agora)["id"],"b")
        self.assertIsNone(aviso_oficial_prioritario([curto],agora))

    def test_horario_diferente_vai_para_a_descricao(self):
        from tools.alerta_14h_roteiro import horarios_por_cidade
        av=[{"severidade":"Extreme","fim":"2026-12-22T17:00:00-03:00","cidades":["São Carlos"]},
            {"severidade":"Extreme","fim":"2026-12-22T23:30:00-03:00","cidades":["Suzano"]}]
        beats,leg,_=horarios_por_cidade(av,([{"fala":"Válido hoje até às 23 horas. Fique atento.","dados":{"validade_painel":"x"}}],"A\nDefesa Civil 199",""))
        self.assertEqual(beats[0]["fala"],"O horário de término muda conforme a cidade e está na descrição. Fique atento.")
        self.assertIn("Até 22/12 às 17h: São Carlos\nAté 22/12 às 23h30: Suzano",leg)

if __name__=="__main__": unittest.main()

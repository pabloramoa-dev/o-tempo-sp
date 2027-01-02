"""Geografia editorial: capital, ABC Paulista, litoral, Vale do Paraíba e serras.

O rodízio é reprodutível e depende somente da data local da PUBLICAÇÃO
e do turno. Reexecuções do mesmo Reel usam os mesmos locais.
"""
from __future__ import annotations
from datetime import date
from functools import lru_cache
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[2]
GRUPOS = ('norte', 'centro', 'oeste', 'leste', 'sul', 'abc', 'litoral', 'vale', 'mantiqueira', 'vale_historico')

@lru_cache(maxsize=1)
def config() -> dict:
    return yaml.safe_load((ROOT / 'config/locais_sp.yaml').read_text(encoding='utf-8'))


def locations(tier: int = 1) -> list[dict]:
    """Catálogo até o tier selecionado; tier 1 mantém âncoras para fixtures."""
    return [p for p in config()['locations'] if p['tier'] <= tier]


def sectors() -> dict:
    return config()['sectors']


def daily_locations(published_on: date, when: str = 'hoje') -> list[dict]:
    """Uma localidade diferente por setor a cada dia, em cada edição.

    - 06h (hoje) e 18h (amanhã) usam opções diferentes no mesmo dia.
    - A edição do dia seguinte não repete a localidade do dia anterior.
    - Todos os setores são obrigatórias e não dependem de sorteio ou estado remoto.
    - O dia é a data LOCAL de publicação, não a data da previsão da Bia.
    """
    if not isinstance(published_on, date):
        raise TypeError('published_on deve ser datetime.date local')
    if when not in ('hoje', 'amanhã'):
        raise ValueError('turno inválido para rodízio')
    shift = 0 if when == 'hoje' else 2
    chosen = []
    for position, key in enumerate(sectors()):
        options = [p for p in locations(2) if p['sector'] == key]
        if len(options) < 3:
            raise ValueError(f'Faltam opções para rodízio no setor {key}')
        if sectors()[key].get('daily_anchor'):
            # A âncora aparece uma vez por dia; o outro turno roda os demais municípios.
            anchor = next(p for p in options if p['tier'] == 1)
            others = [p for p in options if p['tier'] != 1]
            is_anchor = (published_on.toordinal() % 2 == 0) == (when == 'hoje')
            point = anchor if is_anchor else others[(published_on.toordinal() + position) % len(others)]
        else:
            index = (published_on.toordinal() + shift + position * 3) % len(options)
            point = options[index]
        chosen.append(dict(point))
    if len(chosen) != len(sectors()) or {p['sector'] for p in chosen} != set(sectors()):
        raise ValueError('Rodízio sem cobertura integral de capital e litoral')
    return chosen


def display_locations(published_on: date, when: str = 'hoje') -> list[dict]:
    """Cinco pontos reais por região; preserva os representantes do rodízio."""
    anchors = daily_locations(published_on, when)
    selected = []
    for group in GRUPOS:
        rows = [p for p in anchors if sectors()[p['sector']]['group'] == group]
        pool = [p for p in locations(2) if sectors()[p['sector']]['group'] == group]
        offset = (published_on.toordinal() + (2 if when == 'amanhã' else 0)) % len(pool)
        for point in pool[offset:] + pool[:offset]:
            if point['id'] not in {p['id'] for p in rows} and len(rows) < POR_REGIAO:
                rows.append(dict(point))
        if len(rows) != POR_REGIAO:
            raise ValueError(f'Região {group} sem cinco localidades cadastradas')
        selected.extend(rows)
    return selected


POR_REGIAO = 5


def cobertura_completa(itens: list[dict]) -> bool:
    """Regra única do boletim diário: todos os setores e cinco locais distintos por região.

    Vale para os pontos da coleta (`name`) e para os cartões do roteiro (`point`).
    """
    nomes = [p.get('point') or p.get('name') for p in itens]
    if not all(nomes) or len(set(nomes)) != len(nomes) or {p.get('sector') for p in itens} != set(sectors()):
        return False
    grupos = [sectors()[p['sector']]['group'] for p in itens]
    return all(grupos.count(g) == POR_REGIAO for g in GRUPOS)


def validate() -> None:
    c = config()
    setores = c['sectors']
    capital = [s for s in setores.values() if s['group'] in ('norte', 'centro', 'oeste', 'leste', 'sul')]
    litoral = [s for s in setores.values() if s['group'] == 'litoral']
    assert len(capital) == 8 and len(litoral) == 3 and len(setores) == 16, 'esperados 8 setores da capital, 3 do litoral, 4 do interior e o ABC'
    assert {s['group'] for s in setores.values()} == set(GRUPOS), 'região ausente'
    subpref = [name.casefold() for s in capital for name in s['subprefeituras']]
    assert len(subpref) == 32 and len(set(subpref)) == 32, '32 subprefeituras únicas obrigatórias'
    assert all(not s['subprefeituras'] for s in setores.values() if s not in capital), 'litoral não possui subprefeitura da capital'
    pts = c['locations']
    assert len({x['id'] for x in pts}) == len(pts), 'IDs de locais duplicados'
    assert len({x['name'].casefold() for x in pts}) == len(pts), 'Nomes de locais duplicados'
    for key in setores:
        subset = [p for p in pts if p['sector'] == key]
        assert len(subset) >= 3, f'Rodízio com poucas opções: {key}'
        assert len([p for p in subset if p['tier'] == 1]) == 1, f'âncora ausente/duplicada: {key}'
    for p in pts:
        assert p['sector'] in setores, p
        lat, lon = float(p['latitude']), float(p['longitude'])
        if setores[p['sector']]['group'] == 'litoral':
            assert -25.5 < lat < -23.0 and -48.4 < lon < -44.0, f'coordenada costeira suspeita: {p}'
        elif setores[p['sector']]['group'] in ('vale', 'mantiqueira', 'vale_historico'):
            assert -23.6 < lat < -22.3 and -46.2 < lon < -44.0, f'coordenada interior suspeita: {p}'
        else:
            assert -24.0 < lat < -23.3 and -47.0 < lon < -46.2, f'coordenada da capital ou do ABC suspeita: {p}'


if __name__ == '__main__':
    validate()
    print(f'OK: {len(sectors())} setores, 32 subprefeituras, {len(locations(2))} locais no rodízio')

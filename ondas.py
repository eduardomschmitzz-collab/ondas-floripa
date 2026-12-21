#!/usr/bin/env python3
"""Previsão de surfe para Florianópolis: baixa os modelos, calcula a nota de cada praia e avisa.

Uso:  python3 ondas.py            baixa e grava site/dados.json
      python3 ondas.py --avisar   idem, e manda o aviso (se CALLMEBOT_FONE e CALLMEBOT_CHAVE existirem)
"""
import json, os, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from math import cos, exp, pi, radians, sin, sqrt, atan2, degrees
from pathlib import Path

AQUI = Path(__file__).resolve().parent
FUSO = timezone(timedelta(hours=-3))
SITE = os.environ.get('SITE_URL', '').rstrip('/')

# Pontos em mar aberto (norte, leste, sul da ilha) e pontos de vento junto à costa
MAR = [(-27.42, -48.32), (-27.60, -48.34), (-27.78, -48.40)]
VENTO = [(-27.42, -48.38), (-27.60, -48.42), (-27.75, -48.48)]
MODELOS_VENTO = ['icon_seamless', 'gfs_seamless', 'ecmwf_ifs025']

# O que é um mar bom (altura na praia, em metros): zero, começa a ficar ideal, deixa de ser ideal, zero
IDEAL = (0.4, 1.0, 1.5, 3.0)
NOTA_AVISO = 7.0
HORAS_SEGUIDAS = 2


# ---------- física ----------
def fator_praia(praia, direcao, espalha=25):
    """Quanto da altura do mar aberto chega à praia (0 a 1), pela costa em volta e pela direção."""
    soma = total = 0
    for i, aberta in enumerate(praia['aberta']):
        d = (i * 10 - direcao + 180) % 360 - 180
        peso = exp(-0.5 * (d / espalha) ** 2)
        total += peso
        soma += peso * aberta * max(0, cos(radians(i * 10 - praia['frente'])))
    return sqrt(soma / total)


def altura_quebra(h0, t):
    """Altura na arrebentação (Komar e Gaughan, 1972)."""
    return 0.39 * 9.81 ** 0.2 * (t * h0 * h0) ** 0.4 if h0 > 0 and t > 0 else 0.0


def energia_j(h0):
    """Energia da onda por m² de mar, em joules (rho g Hs² / 16), a mesma medida usada pelo Surfguru."""
    return 1025 * 9.81 * h0 * h0 / 16


def potencia_kw(h0, t):
    """Potência por metro de frente de onda, em kW (período de energia ~ 0,9 do período de pico)."""
    return 1025 * 9.81 ** 2 * h0 * h0 * 0.9 * t / (64 * pi) / 1000


def rampa(x, pontos):
    if x <= pontos[0][0]:
        return pontos[0][1]
    for (x0, y0), (x1, y1) in zip(pontos, pontos[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return pontos[-1][1]


def nota_tamanho(h):
    a, b, c, d = IDEAL
    return rampa(h, [(a, 0), (b, 1), (c, 1), (d, 0)])


def nota_periodo(t):
    return rampa(t, [(4, 0.05), (6, 0.2), (8, 0.5), (10, 0.8), (12, 1)])


def nota_vento(vel, direcao, frente):
    """Terral (de terra para o mar) ajuda; maral atrapalha rápido."""
    maral = cos(radians(direcao - frente))
    terral = rampa(vel, [(0, 1), (25, 1), (40, 0.6), (60, 0.2)])
    lateral = rampa(vel, [(0, 1), (6, 0.95), (15, 0.65), (25, 0.35), (40, 0.1)])
    contra = rampa(vel, [(0, 1), (6, 0.9), (12, 0.55), (20, 0.25), (30, 0.05)])
    return terral * -maral + lateral * (1 + maral) if maral < 0 else contra * maral + lateral * (1 - maral)


def tipo_vento(vel, direcao, frente):
    if vel < 6:
        return 'fraco'
    m = cos(radians(direcao - frente))
    return 'terral' if m < -0.5 else 'maral' if m > 0.5 else 'lateral'


def nota_mare(posicao):
    """0 = seca, 1 = cheia. Peso pequeno: em Floripa a maré varia pouco."""
    return 1 - 0.8 * abs(posicao - 0.5)


def nota(h, t, vel, direcao, frente, mare):
    v = (nota_tamanho(h) ** 0.50 * nota_vento(vel, direcao, frente) ** 0.60
         * nota_periodo(t) ** 0.40 * nota_mare(mare) ** 0.05)
    return round(10 * v, 1)


# ---------- dados ----------
def baixar(url, params):
    url += '?' + urllib.parse.urlencode(params, safe=',')
    for tentativa in range(3):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return json.load(r)
        except (urllib.error.URLError, TimeoutError, ValueError):
            if tentativa == 2:
                raise
            time.sleep(5 * (tentativa + 1))


def coords(pts):
    return {'latitude': ','.join(str(p[0]) for p in pts), 'longitude': ','.join(str(p[1]) for p in pts),
            'timezone': 'America/Sao_Paulo', 'forecast_days': 7}


def partes(modelo, h, i):
    """Componentes do mar em um modelo: lista de (altura, período de pico, direção, espalhamento)."""
    def c(alt, per, dire, fator=1, espalha=25):
        a, p, d = (h.get(k, [None] * (i + 1))[i] for k in (alt, per, dire))
        return [(a, p * fator, d, espalha)] if a and p and d is not None else []
    if modelo == 'ecmwf_wam':  # só fornece o mar total
        return c('wave_height', 'wave_peak_period', 'wave_direction', espalha=30)
    if modelo == 'dwd_gwam':
        return (c('swell_wave_height', 'swell_wave_peak_period', 'swell_wave_direction')
                + c('wind_wave_height', 'wind_wave_period', 'wind_wave_direction', 1.2, 35))
    f = 1.2 if modelo == 'meteofrance_wave' else 1  # o francês dá período médio; o de pico é ~20% maior
    return (c('swell_wave_height', 'swell_wave_period', 'swell_wave_direction', f)
            + c('secondary_swell_wave_height', 'secondary_swell_wave_period', 'secondary_swell_wave_direction', f)
            + c('wind_wave_height', 'wind_wave_period', 'wind_wave_direction', f, 35))


CAMPOS = ('wave_height wave_direction wave_peak_period swell_wave_height swell_wave_period swell_wave_peak_period '
          'swell_wave_direction wind_wave_height wind_wave_period wind_wave_direction secondary_swell_wave_height '
          'secondary_swell_wave_period secondary_swell_wave_direction').split()
MODELOS_MAR = ['meteofrance_wave', 'dwd_gwam', 'ecmwf_wam', 'ncep_gfswave025']


def buscar():
    mar = {}
    for m in MODELOS_MAR:
        try:
            r = baixar('https://marine-api.open-meteo.com/v1/marine',
                       {**coords(MAR), 'hourly': ','.join(CAMPOS), 'models': m, 'cell_selection': 'sea'})
            if any(x for x in r[0]['hourly']['wave_height']):
                mar[m] = r
        except Exception as e:  # um modelo fora do ar não derruba a previsão
            print(f'aviso: modelo {m} indisponível ({e})', file=sys.stderr)
    if len(mar) < 2:
        raise SystemExit('Menos de 2 modelos de onda disponíveis: previsão não atualizada.')
    mare = baixar('https://marine-api.open-meteo.com/v1/marine', {**coords(MAR[1:2]), 'hourly': 'sea_level_height_msl,sea_surface_temperature'})
    vento = baixar('https://api.open-meteo.com/v1/forecast',
                   {**coords(VENTO), 'hourly': 'wind_speed_10m,wind_direction_10m,wind_gusts_10m',
                    'models': ','.join(MODELOS_VENTO)})
    ceu = baixar('https://api.open-meteo.com/v1/forecast',
                 {**coords(VENTO[1:2]), 'hourly': 'temperature_2m,precipitation,weather_code', 'daily': 'sunrise,sunset'})
    return mar, mare, vento, ceu


def media_vento(h, i):
    x = y = 0
    vel, raj, n = [], [], 0
    for m in MODELOS_VENTO:
        v, d, g = (h.get(f'{k}_{m}', [None] * (i + 1))[i] for k in ('wind_speed_10m', 'wind_direction_10m', 'wind_gusts_10m'))
        if v is None or d is None:
            continue
        x += v * sin(radians(d)); y += v * cos(radians(d)); n += 1
        vel.append(v)
        if g is not None:
            raj.append(max(g, v))
    if not n:
        return None
    return sum(vel) / n, degrees(atan2(x, y)) % 360, sum(raj) / len(raj) if raj else None


def extremos(horas, nivel):
    """Horários de maré cheia e seca, refinados por parábola entre as horas."""
    out = []
    for i in range(1, len(nivel) - 1):
        a, b, c = nivel[i - 1:i + 2]
        if None in (a, b, c) or not ((b > a and b >= c) or (b < a and b <= c)):
            continue
        den = a - 2 * b + c
        d = 0.5 * (a - c) / den if den else 0
        quando = datetime.fromisoformat(horas[i]) + timedelta(minutes=round(60 * d))
        out.append({'hora': quando.isoformat(timespec='minutes'), 'nivel': round(b - 0.25 * (a - c) * d, 2),
                    'tipo': 'cheia' if b > a else 'seca'})
    return out


def media_circular(graus):
    return degrees(atan2(sum(sin(radians(g)) for g in graus), sum(cos(radians(g)) for g in graus))) % 360


def mar_aberto(mar, ponto, n):
    """Mar ao largo de uma região: média dos modelos e, do modelo francês, cada ondulação separada."""
    r = {k: [] for k in ('altura', 'periodo', 'direcao', 'energia', 'potencia', 'minimo', 'maximo', 'partes')}
    for i in range(n):
        res = []
        for m, pts in mar.items():
            h = pts[ponto]['hourly']
            ch = partes(m, h, i)
            hs = h['wave_height'][i]
            if ch and hs:
                _, t, d, _ = max(ch, key=lambda x: x[0] ** 2 * x[1])
                res.append((hs, t, d))
        if len(res) < 2:
            for k in r:
                r[k].append(None)
            continue
        hs, t = (sum(x[k] for x in res) / len(res) for k in (0, 1))
        fr = mar.get('meteofrance_wave')
        cada = []
        if fr:
            q = fr[ponto]['hourly']
            for rot, c in (('Principal', 'swell_wave'), ('Secundária', 'secondary_swell_wave'), ('Vagas de vento', 'wind_wave')):
                a, p, g = (q[f'{c}_{x}'][i] for x in ('height', 'period', 'direction'))
                if a and a >= 0.1 and p and g is not None:
                    cada.append([rot, round(a, 1), round(p * 1.2), round(g)])
        for k, x in zip(r, (round(hs, 2), round(t, 1), round(media_circular([x[2] for x in res])), round(energia_j(hs)),
                            round(potencia_kw(hs, t), 1), min(x[0] for x in res), max(x[0] for x in res), cada)):
            r[k].append(x)
    return r


def calcular(mar, mare, vento, ceu, praias, agora):
    horas = ceu['hourly']['time']
    n = len(horas)
    nivel = mare['hourly']['sea_level_height_msl']
    pos = []
    for i in range(n):
        j = [x for x in nivel[max(0, i - 12):i + 13] if x is not None]
        pos.append((nivel[i] - min(j)) / (max(j) - min(j)) if j and nivel[i] is not None and max(j) > min(j) else 0.5)
    ventos = [[media_vento(p['hourly'], i) for i in range(n)] for p in vento]
    saida = []
    for p in praias:
        r = {k: [] for k in ('altura', 'periodo', 'direcao', 'energia', 'nota', 'confianca', 'tipo_vento')}
        cache = {}
        def fator(d, e):
            k = (round(d), e)
            if k not in cache:
                cache[k] = fator_praia(p, *k)
            return cache[k]
        for i in range(n):
            res = []
            for m, pts in mar.items():
                ch = [(a * fator(d, e), t, d) for a, t, d, e in partes(m, pts[p['ponto']]['hourly'], i)]
                if not ch:
                    continue
                h0 = sqrt(sum(a * a for a, _, _ in ch))
                _, t, d = max(ch, key=lambda x: x[0] ** 2 * x[1])
                res.append((altura_quebra(h0, t) * p['ajuste'], t, d, energia_j(h0)))
            v = ventos[p['ponto']][i]
            if len(res) < 2 or v is None:
                for k in r:
                    r[k].append(None)
                continue
            q = len(res)
            h, t, e = (sum(x[k] for x in res) / q for k in (0, 1, 3))
            d = media_circular([x[2] for x in res])
            desvio = sqrt(sum((x[0] - h) ** 2 for x in res) / q) / h if h > 0.05 else 0
            dias = (datetime.fromisoformat(horas[i]) - agora.replace(tzinfo=None)).total_seconds() / 86400
            conf = 'baixa' if dias > 5 or desvio > 0.35 else 'alta' if dias <= 2 and desvio <= 0.18 else 'media'
            for k, x in zip(r, (round(h, 2), round(t, 1), round(d), round(e), nota(h, t, v[0], v[1], p['frente'], pos[i]),
                                conf, tipo_vento(v[0], v[1], p['frente']))):
                r[k].append(x)
        saida.append({'nome': p['nome'], 'regiao': p['regiao'], 'ponto': p['ponto'], 'lat': p['lat'], 'lon': p['lon'], **r})
    return {
        'gerado': agora.isoformat(timespec='minutes'), 'modelos_mar': list(mar), 'nota_aviso': NOTA_AVISO,
        'horas': horas, 'sol': [list(x) for x in zip(ceu['daily']['sunrise'], ceu['daily']['sunset'])],
        'mare': {'nivel': nivel, 'extremos': extremos(horas, nivel)},
        'vento': [{'vel': [x and round(x[0]) for x in v], 'dir': [x and round(x[1]) for x in v],
                   'rajada': [x and x[2] and round(x[2]) for x in v]} for v in ventos],
        'mar': [mar_aberto(mar, k, n) for k in range(len(MAR))], 'agua': mare['hourly'].get('sea_surface_temperature'),
        'chuva': ceu['hourly']['precipitation'], 'temp': ceu['hourly']['temperature_2m'], 'praias': saida}


# ---------- avisos ----------
def janelas(d, agora, dias=2):
    """Blocos de horas boas, com luz do dia, hoje e amanhã: {data: [melhor janela de cada praia]}."""
    limite = agora.date() + timedelta(days=dias)
    sol = {a[:10]: (a, b) for a, b in d['sol']}
    out = {}
    for p in d['praias']:
        bloco = []
        for i, h in enumerate(d['horas'] + ['fim']):
            boa = False
            if h != 'fim':
                q = datetime.fromisoformat(h).replace(tzinfo=FUSO)
                a, b = sol[h[:10]]
                boa = (agora <= q and q.date() < limite and a <= h <= b and p['nota'][i] is not None
                       and p['nota'][i] >= NOTA_AVISO and p['confianca'][i] != 'baixa')
            if bloco and (not boa or h[:10] != d['horas'][bloco[0]][:10]):
                if len(bloco) >= HORAS_SEGUIDAS:
                    k = max(bloco, key=lambda j: p['nota'][j])
                    out.setdefault(d['horas'][k][:10], []).append(
                        {'praia': p['nome'], 'de': d['horas'][bloco[0]][11:13], 'ate': d['horas'][bloco[-1]][11:13],
                         'nota': p['nota'][k], 'altura': p['altura'][k], 'periodo': p['periodo'][k],
                         'energia': p['energia'][k], 'vento': p['tipo_vento'][k], 'vel': d['vento'][p['ponto']]['vel'][k]})
                bloco = []
            if boa:
                bloco.append(i)
    return {dia: sorted(v, key=lambda x: -x['nota']) for dia, v in out.items()}


def mensagem(dia, lista, agora):
    vistos, top = set(), []
    for x in lista:
        if x['praia'] not in vistos:
            vistos.add(x['praia']); top.append(x)
    quando = 'Hoje' if dia == agora.date().isoformat() else 'Amanhã'
    linhas = [f'🌊 {quando} ({dia}) tem mar bom em Floripa']
    for x in top[:3]:
        vento = 'vento fraco' if x['vento'] == 'fraco' else f"vento {x['vento']} {x['vel']} km/h"
        linhas.append(f"{x['praia']}: nota {x['nota']}, das {x['de']}h às {x['ate']}h. {x['altura']:.1f} m, "
                      f"{x['periodo']:.0f} s, {x['energia']} J, {vento}")
    if SITE:
        linhas.append(SITE)
    return '\n'.join(linhas)


def novos_avisos(jan, enviados):
    """Avisa uma vez por dia de surfe; repete só se a melhor nota subir 1,5 ou mais."""
    return {dia: l for dia, l in jan.items() if dia not in enviados or l[0]['nota'] >= enviados[dia] + 1.5}


def enviados_antes():
    """Lê do site publicado o que já foi avisado. None = não deu para saber (então não avisa)."""
    if not SITE:
        return {}
    try:
        with urllib.request.urlopen(f'{SITE}/dados.json?t={int(time.time())}', timeout=30) as r:
            return json.load(r).get('enviados', {})
    except urllib.error.HTTPError as e:
        return {} if e.code == 404 else None
    except Exception:
        return None


def enviar(texto):
    fone, chave = os.environ.get('CALLMEBOT_FONE'), os.environ.get('CALLMEBOT_CHAVE')
    if not (fone and chave):
        print('Aviso não enviado (WhatsApp não configurado):\n' + texto)
        return False
    url = 'https://api.callmebot.com/whatsapp.php?' + urllib.parse.urlencode({'phone': fone, 'text': texto, 'apikey': chave})
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            print('WhatsApp: resposta', r.status)
            return r.status == 200
    except Exception as e:  # não imprime a URL: ela contém o telefone e a chave
        print('WhatsApp falhou:', type(e).__name__, file=sys.stderr)
        return False


def main():
    agora = datetime.now(FUSO)
    praias = json.loads((AQUI / 'praias.json').read_text(encoding='utf-8'))
    dados = calcular(*buscar(), praias, agora)
    antes = enviados_antes()
    enviados = {k: v for k, v in (antes or {}).items() if k >= agora.date().isoformat()}
    if '--avisar' in sys.argv:
        if not 6 <= agora.hour <= 21:
            print('Fora do horário de aviso (6h às 21h).')
        elif antes is None:
            print('Histórico de avisos ilegível: nenhum aviso nesta rodada.', file=sys.stderr)
        else:
            for dia, lista in novos_avisos(janelas(dados, agora), enviados).items():
                if enviar(mensagem(dia, lista, agora)):
                    enviados[dia] = lista[0]['nota']
    dados['enviados'] = enviados
    (AQUI / 'site' / 'dados.json').write_text(json.dumps(dados, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print('Previsão gravada:', dados['gerado'], '| modelos:', ', '.join(dados['modelos_mar']))


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""
Cálculos do Flight-Tracker (Guaereo), sem dependência do Streamlit.

Os parâmetros das aeronaves e o modelo de perfil de voo são os MESMOS do site
Estimativa de Tempo de Voo (https://jfguatura.github.io/estimativa_de_voo/):
  - subida : altitude de cruzeiro ÷ razão média de subida, a velocidade média de subida
  - cruzeiro: distância restante ÷ velocidade de cruzeiro
  - descida : altitude de cruzeiro ÷ razão média de descida, a velocidade média de descida
  - distância: linha reta (haversine) × FATOR_ROTA
Resultado: tempo em voo (decolagem ao pouso), sem táxi.
"""
from math import asin, atan2, cos, radians, sin, sqrt

FATOR_ROTA = 1.05  # +5% na distância: rotas aéreas, vento e controle de tráfego

AERONAVES = {
    'VC-1 (Airbus A319)': {
        'altitude_cruzeiro_ft': 35000,
        'razao_subida_fpm': 1500, 'vel_subida_kmh': 500,
        'vel_cruzeiro_kmh': 830,
        'razao_descida_fpm': 1800, 'vel_descida_kmh': 600,
        'fonte': 'Cruzeiro Mach 0,78 (~830 km/h), típico da família A320. Subida média de 1.500 ft/min '
                 '(~23 min até 35.000 ft), conforme perfil de referência do A319 (SKYbrary).',
    },
    'VC-2 (Embraer E-190)': {
        'altitude_cruzeiro_ft': 37000,
        'razao_subida_fpm': 2200, 'vel_subida_kmh': 480,
        'vel_cruzeiro_kmh': 829,
        'razao_descida_fpm': 1800, 'vel_descida_kmh': 580,
        'fonte': 'Cruzeiro normal do E190, Mach 0,78 (~829 km/h). Subida de 2.200 ft/min (~17 min), '
                 'compatível com os 16 min até o FL350 da ficha técnica da Embraer.',
    },
    'KC-30 (Airbus A330)': {
        'altitude_cruzeiro_ft': 41000,
        'razao_subida_fpm': 2000, 'vel_subida_kmh': 550,
        'vel_cruzeiro_kmh': 870,
        'razao_descida_fpm': 2000, 'vel_descida_kmh': 650,
        'fonte': 'Cruzeiro do A330-200, Mach 0,82 (~870 km/h, Airbus). Altitude e subida/descida: a confirmar.',
    },
}

NOTA_ESTIMATIVAS = ('Velocidades médias de subida e descida, razões de descida e valores do KC-30 são '
                    'estimativas da ferramenta. Fator de rota de 5% adotado pela ferramenta.')


def calcular_distancia(lat1, lon1, lat2, lon2):
    """Distância em linha reta (haversine, raio 6.371 km), igual à do site."""
    r = radians
    a = sin(r(lat2 - lat1) / 2) ** 2 + cos(r(lat1)) * cos(r(lat2)) * sin(r(lon2 - lon1) / 2) ** 2
    return 6371 * 2 * atan2(sqrt(a), sqrt(1 - a))


def distancia_ate_rota(lat, lon, lat1, lon1, lat2, lon2):
    """Distância (km) de um ponto ao arco de círculo máximo entre origem e destino."""
    R = 6371.0
    d13 = calcular_distancia(lat1, lon1, lat, lon) / R

    def rumo(la1, lo1, la2, lo2):
        la1, lo1, la2, lo2 = map(radians, (la1, lo1, la2, lo2))
        y = sin(lo2 - lo1) * cos(la2)
        x = cos(la1) * sin(la2) - sin(la1) * cos(la2) * cos(lo2 - lo1)
        return atan2(y, x)

    t13 = rumo(lat1, lon1, lat, lon)
    t12 = rumo(lat1, lon1, lat2, lon2)
    xt = asin(max(-1.0, min(1.0, sin(d13) * sin(t13 - t12))))
    return abs(xt) * R


def parametros(tipo_aeronave, custom=None):
    """Parâmetros da aeronave; para 'Custom', usa o dicionário informado pelo usuário."""
    if tipo_aeronave in AERONAVES:
        return AERONAVES[tipo_aeronave]
    if tipo_aeronave == 'Custom' and custom:
        v = custom['vel_kmh']
        return {
            'altitude_cruzeiro_ft': custom['altitude_ft'],
            'razao_subida_fpm': custom['razao_subida_fpm'], 'vel_subida_kmh': v,
            'vel_cruzeiro_kmh': v,
            'razao_descida_fpm': custom['razao_descida_fpm'], 'vel_descida_kmh': v,
            'fonte': 'Parâmetros informados pelo usuário.',
        }
    raise ValueError('Tipo de aeronave não especificado corretamente.')


def _fases(p, dist_km, alt_inicial_ft=0.0, vel_cruzeiro=None):
    """Subida (a partir de alt_inicial_ft) + cruzeiro + descida sobre dist_km (já com fator de rota)."""
    alt = p['altitude_cruzeiro_ft']
    frac_sub = max(0.0, (alt - alt_inicial_ft) / alt)
    t_sub = frac_sub * alt / p['razao_subida_fpm'] / 60
    t_des = alt / p['razao_descida_fpm'] / 60
    d_sub = p['vel_subida_kmh'] * t_sub
    d_des = p['vel_descida_kmh'] * t_des
    d_cru = dist_km - d_sub - d_des
    if d_cru <= 0:
        # Trecho curto: não atinge a altitude de cruzeiro; subida e descida proporcionais
        k = dist_km / (d_sub + d_des) if (d_sub + d_des) > 0 else 0
        d_sub, d_des, t_sub, t_des, d_cru = d_sub * k, d_des * k, t_sub * k, t_des * k, 0.0
    vc = vel_cruzeiro or p['vel_cruzeiro_kmh']
    t_cru = d_cru / vc if vc > 0 else 0
    return {
        'subida': {'dist_km': d_sub, 'tempo_h': t_sub},
        'cruzeiro': {'dist_km': d_cru, 'tempo_h': t_cru},
        'descida': {'dist_km': d_des, 'tempo_h': t_des},
        'tempo_total_h': t_sub + t_cru + t_des,
    }


def calcular_perfil_de_voo(distancia_reta_km, p):
    """Perfil teórico completo, decolagem ao pouso."""
    dist = distancia_reta_km * FATOR_ROTA
    perfil = _fases(p, dist)
    perfil['distancia_voo_km'] = dist
    perfil['altitude_cruzeiro_ft'] = p['altitude_cruzeiro_ft']
    return perfil


def fora_da_rota(dist_rota_km, distancia_total_reta_km):
    """Aeronave longe demais da linha origem-destino para estar neste trecho."""
    return dist_rota_km > max(50.0, 0.15 * distancia_total_reta_km)


def estimar_restante(p, dist_restante_reta_km, dist_percorrida_reta_km, altitude_ft, em_solo, gs_kmh):
    """
    Fase atual e tempo restante (h) a partir da posição real da aeronave.
    - em solo: considera o voo inteiro a partir de agora (decolagem imediata)
    - descida: perto do destino (dentro da distância de descida a partir da altitude atual)
    - subida: abaixo de 85% da altitude de cruzeiro e ainda na primeira metade do trecho
    - cruzeiro: usa a velocidade real sobre o solo, se disponível (inclui o efeito do vento)
    """
    dist = dist_restante_reta_km * FATOR_ROTA
    alt_cruz = p['altitude_cruzeiro_ft']

    if em_solo:
        return 'em solo', _fases(p, dist)['tempo_total_h']

    alt = max(0.0, altitude_ft or 0.0)
    t_des = alt / p['razao_descida_fpm'] / 60
    d_des = p['vel_descida_kmh'] * t_des
    if dist <= d_des:
        return 'descida', dist / p['vel_descida_kmh']

    if alt < 0.85 * alt_cruz:
        if dist_percorrida_reta_km < dist_restante_reta_km:
            return 'subida', _fases(p, dist, alt_inicial_ft=alt)['tempo_total_h']
        # Abaixo do cruzeiro e já na segunda metade do trecho: aproximação/descida
        return 'descida', dist / p['vel_descida_kmh']

    vel_real = gs_kmh if gs_kmh and gs_kmh > 300 else None

    # Cruzeiro (ou nivelado abaixo da altitude prevista): cruzeiro até o ponto de descida
    vc = vel_real or p['vel_cruzeiro_kmh']
    return 'cruzeiro', (dist - d_des) / vc + t_des


def formatar_duracao(horas):
    total = int(round(horas * 60))
    return f"{total // 60}h {total % 60:02d}min"

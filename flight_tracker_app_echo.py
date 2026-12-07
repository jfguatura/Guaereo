# -*- coding: utf-8 -*-
"""
Flight-Tracker App (Guaereo)
Estimativa de tempo de voo teórico e rastreamento em tempo real de aeronaves.

O modelo de cálculo e os parâmetros das aeronaves ficam em calculos.py e são os
mesmos do site Estimativa de Tempo de Voo (jfguatura.github.io/estimativa_de_voo).
"""

from datetime import datetime, timedelta, timezone
from math import log2
from zoneinfo import ZoneInfo

import folium
import pandas as pd
import requests
import streamlit as st
from airportsdata import load
from streamlit_autorefresh import st_autorefresh
from streamlit_folium import st_folium

from calculos import (
    AERONAVES, FATOR_ROTA, NOTA_ESTIMATIVAS, calcular_distancia, calcular_perfil_de_voo,
    distancia_ate_rota, estimar_restante, formatar_duracao, fora_da_rota, parametros,
)

FUSO_BRASILIA = ZoneInfo("America/Sao_Paulo")
AVISO = "Estimativa para planejamento. Não substitui o plano de voo oficial."
INTERVALO_ENCONTRADA_MS = 60_000     # atualização com a aeronave encontrada
INTERVALO_NAO_ENCONTRADA_MS = 30_000  # nova tentativa quando não encontrada
HEADERS = {"User-Agent": "Guaereo-FlightTracker/1.0 (+https://flight-tracker.streamlit.app)"}

# ========================
# Configuração do App
# ========================
st.set_page_config(page_title="Flight-Tracker", layout="wide")
st.title("✈️ Flight-Tracker")
st.markdown("Estimativa de tempo de voo teórico e rastreamento em tempo real de aeronaves.")
st.caption(f"⚠️ {AVISO}")


# ========================
# Dados dos aeroportos (carregados uma vez e mantidos em cache)
# ========================
@st.cache_data(show_spinner=False)
def carregar_aeroportos():
    dados = load('ICAO')
    df = pd.DataFrame(dados).T.dropna(subset=['lat', 'lon'])
    df['country'] = df['country'].fillna('??')
    df['city'] = df['city'].fillna('Desconhecido')
    return dados, df


airports, df_airports = carregar_aeroportos()


# ========================
# Rastreamento (fontes em cascata, resultado em cache por 20 s)
# ========================
def _ler_adsb_v2(url, fonte):
    """Formato comum do ADSB.lol e do airplanes.live (API v2, estilo readsb)."""
    resp = requests.get(url, headers=HEADERS, timeout=5)
    resp.raise_for_status()
    ac_list = resp.json().get("ac") or []
    if not ac_list:
        return None
    ac = ac_list[0]
    lat, lon = ac.get("lat"), ac.get("lon")
    if lat is None or lon is None:
        return None
    alt = ac.get("alt_baro")
    gs = ac.get("gs")  # knots
    return {
        "latitude": float(lat),
        "longitude": float(lon),
        "velocity": float(gs) * 1.852 if gs is not None else None,  # km/h
        "altitude_ft": float(alt) if isinstance(alt, (int, float)) else None,
        "em_solo": alt == "ground",
        "callsign": (ac.get("flight") or "").strip(),
        "fonte": fonte,
    }


def consultar_adsb_lol(icao24):
    return _ler_adsb_v2(f"https://api.adsb.lol/v2/icao/{icao24}", "ADSB.lol")


def consultar_airplanes_live(icao24):
    return _ler_adsb_v2(f"https://api.airplanes.live/v2/hex/{icao24}", "airplanes.live")


def consultar_opensky(icao24):
    resp = requests.get("https://opensky-network.org/api/states/all",
                        params={"icao24": icao24}, headers=HEADERS, timeout=6)
    resp.raise_for_status()
    states = resp.json().get("states")
    if not states:
        return None
    s = states[0]
    lon, lat, alt_m, em_solo, vel_ms = s[5], s[6], s[7], s[8], s[9]
    if lat is None or lon is None:
        return None
    return {
        "latitude": float(lat),
        "longitude": float(lon),
        "velocity": float(vel_ms) * 3.6 if vel_ms is not None else None,
        "altitude_ft": float(alt_m) * 3.28084 if alt_m is not None else None,
        "em_solo": bool(em_solo),
        "callsign": (s[1] or "").strip(),
        "fonte": "OpenSky",
    }


@st.cache_data(ttl=20, show_spinner=False)
def consultar_aeronave(icao24):
    """ADSB.lol (mais estável hoje) → airplanes.live → OpenSky. Devolve (resultado, falhas)."""
    falhas = []
    for consultor in (consultar_adsb_lol, consultar_airplanes_live, consultar_opensky):
        try:
            resultado = consultor(icao24)
            if resultado:
                return resultado, falhas
            falhas.append(f"{consultor.__name__.replace('consultar_', '')}: não encontrada")
        except Exception as e:  # noqa: BLE001 - qualquer falha passa para a próxima fonte
            falhas.append(f"{consultor.__name__.replace('consultar_', '')}: {type(e).__name__}")
    return None, falhas


def n(valor):
    """Número inteiro com separador de milhar brasileiro (ex.: 35.000)."""
    return f"{valor:,.0f}".replace(",", ".")


def timezone_segura(tz_str):
    try:
        return ZoneInfo(tz_str)
    except Exception:
        return ZoneInfo("UTC")


def hora_com_dia(dt, referencia):
    """HH:MM com indicação de dia seguinte/anterior em relação à referência."""
    dias = (dt.date() - referencia.date()).days
    sufixo = f" (+{dias} dia{'s' if dias > 1 else ''})" if dias > 0 else (f" ({dias} dia)" if dias < 0 else "")
    return dt.strftime('%H:%M') + sufixo


# ========================
# Sidebar — Entrada de Dados
# ========================
with st.sidebar:
    st.header("✈️ Dados do Voo")

    tipo_aeronave = st.selectbox("Selecione a aeronave", options=list(AERONAVES.keys()) + ['Custom'])

    custom = None
    if tipo_aeronave == 'Custom':
        custom = {
            'vel_kmh': st.number_input("Velocidade média (km/h)", min_value=100.0, max_value=1200.0, value=850.0),
            'altitude_ft': st.number_input("Altitude de cruzeiro (ft)", min_value=10000, max_value=50000, value=35000),
            'razao_subida_fpm': st.number_input("Razão de subida (ft/min)", min_value=500, max_value=3000, value=2000),
            'razao_descida_fpm': st.number_input("Razão de descida (ft/min)", min_value=500, max_value=3000, value=1800),
        }

    st.markdown("### 🚩 Selecione os aeroportos")
    modo_selecao = st.radio("Modo de seleção dos aeroportos:", ["Por código ICAO", "Por país e cidade"])

    if modo_selecao == "Por código ICAO":
        origem = st.text_input("Código ICAO do aeroporto de origem", value="SBGR").strip().upper()
        destino = st.text_input("Código ICAO do aeroporto de destino", value="SBRJ").strip().upper()
    else:
        paises = sorted(df_airports['country'].unique())
        if 'BR' in paises:  # Brasil primeiro
            paises.remove('BR')
            paises.insert(0, 'BR')

        def escolher_aeroporto(rotulo, chave):
            st.subheader(rotulo)
            pais = st.selectbox("País (código ISO)", paises, key=f"pais_{chave}")
            cidades = sorted(df_airports[df_airports['country'] == pais]['city'].unique())
            cidade = st.selectbox("Cidade", cidades, key=f"cidade_{chave}")
            opcoes = df_airports[(df_airports['country'] == pais) & (df_airports['city'] == cidade)]
            return st.selectbox(
                "Aeroporto", list(opcoes.index),
                format_func=lambda x: f"{x} — {opcoes.loc[x]['name']}", key=f"aero_{chave}",
            )

        origem = escolher_aeroporto("🛫 Origem", "origem")
        destino = escolher_aeroporto("🛬 Destino", "destino")

    partida_hora = st.time_input("Horário de partida (Brasília)", value=datetime.strptime("10:00", "%H:%M").time(),
                                 step=timedelta(minutes=5))

    st.markdown("---")
    rastrear = st.checkbox("🔎 Ativar rastreamento em tempo real (ICAO24)")
    icao24 = ""
    if rastrear:
        icao24 = st.text_input("Código ICAO24 da aeronave (hexadecimal)", value="e49102").strip().lower()
    st.markdown("---")


# ========================
# Estimativa teórica
# ========================
origem_info = airports.get(origem)
destino_info = airports.get(destino)
if not origem_info or not destino_info:
    st.error("Código ICAO de origem ou destino inválido.")
    st.stop()
if origem == destino:
    st.error("Origem e destino são o mesmo aeroporto.")
    st.stop()

p = parametros(tipo_aeronave, custom)
lat1, lon1 = origem_info['lat'], origem_info['lon']
lat2, lon2 = destino_info['lat'], destino_info['lon']
distancia = calcular_distancia(lat1, lon1, lat2, lon2)
perfil = calcular_perfil_de_voo(distancia, p)
tempo_teorico = perfil['tempo_total_h']

tz_destino_str = destino_info.get('tz') or 'UTC'
tz_destino = timezone_segura(tz_destino_str)
hoje = datetime.now(FUSO_BRASILIA)
partida = hoje.replace(hour=partida_hora.hour, minute=partida_hora.minute, second=0, microsecond=0)
chegada = partida + timedelta(minutes=round(tempo_teorico * 60))  # mesmo arredondamento da duração
chegada_local = chegada.astimezone(tz_destino)

st.subheader("🧠 Estimativa Teórica")
st.markdown(f"""
- **Origem:** {origem} — {origem_info['name']} ({origem_info['city']}, {origem_info['country']})
- **Destino:** {destino} — {destino_info['name']} ({destino_info['city']}, {destino_info['country']})
- **Distância em linha reta:** {n(distancia)} km · **com fator de rota (+{round((FATOR_ROTA - 1) * 100)}%):** {n(perfil['distancia_voo_km'])} km
- **Altitude de cruzeiro:** {n(perfil['altitude_cruzeiro_ft'])} ft
- **Tempo estimado de voo:** {formatar_duracao(tempo_teorico)}
- **Partida (Brasília):** {partida.strftime('%H:%M')}
- **Chegada (Brasília):** {hora_com_dia(chegada, partida)}
- **Chegada (hora local, {tz_destino_str}):** {hora_com_dia(chegada_local, partida.astimezone(tz_destino))}
""")

with st.expander("📊 Perfil de voo e parâmetros"):
    col1, col2, col3 = st.columns(3)
    for col, fase, rotulo in ((col1, 'subida', 'Subida'), (col2, 'cruzeiro', 'Cruzeiro'), (col3, 'descida', 'Descida')):
        with col:
            st.metric(rotulo, f"{perfil[fase]['tempo_h'] * 60:.0f} min")
            st.caption(f"{n(perfil[fase]['dist_km'])} km")
    st.markdown(f"""
| Parâmetro | Valor |
|---|---|
| Altitude de cruzeiro | {n(p['altitude_cruzeiro_ft'])} ft |
| Subida | {n(p['razao_subida_fpm'])} ft/min a {n(p['vel_subida_kmh'])} km/h |
| Cruzeiro | {n(p['vel_cruzeiro_kmh'])} km/h |
| Descida | {n(p['razao_descida_fpm'])} ft/min a {n(p['vel_descida_kmh'])} km/h |
| Fator de rota | +{round((FATOR_ROTA - 1) * 100)}% na distância |
""")
    st.caption(f"Fonte: {p['fonte']} {NOTA_ESTIMATIVAS} Tempo em voo (decolagem ao pouso), sem táxi. "
               "Mesmos parâmetros do site Estimativa de Tempo de Voo.")


# ========================
# Rastreamento em Tempo Real
# ========================
dados_validos = False
posicao = None

if rastrear and icao24:
    if len(icao24) != 6 or any(c not in "0123456789abcdef" for c in icao24):
        st.warning("O código ICAO24 tem 6 caracteres hexadecimais (0-9, a-f). Ex.: e49102.")
    else:
        with st.spinner("🔍 Buscando dados em tempo real..."):
            resultado, falhas = consultar_aeronave(icao24)

        if resultado:
            dados_validos = True
            posicao = (resultado["latitude"], resultado["longitude"])
            fonte = resultado["fonte"]
            em_solo = resultado["em_solo"]
            altitude_ft = 0.0 if em_solo else resultado["altitude_ft"]
            velocidade = resultado["velocity"]

            dist_restante = calcular_distancia(posicao[0], posicao[1], lat2, lon2)
            dist_percorrida = calcular_distancia(lat1, lon1, posicao[0], posicao[1])
            dist_rota = distancia_ate_rota(posicao[0], posicao[1], lat1, lon1, lat2, lon2)

            st.subheader("📡 Rastreamento em Tempo Real")
            st.caption(f"Fonte dos dados: **{fonte}** · atualização a cada {INTERVALO_ENCONTRADA_MS // 1000} s")

            if fora_da_rota(dist_rota, distancia) or dist_restante > distancia * 1.2:
                st.warning(f"⚠️ A aeronave está a {dist_rota:.0f} km da rota {origem} → {destino}. "
                           "Confira se o código ICAO24 e o trecho estão corretos; a chegada abaixo pode não fazer sentido.")

            if em_solo and dist_restante < 10:
                fase, tempo_h = "pousou", 0.0
            else:
                fase, tempo_h = estimar_restante(p, dist_restante, dist_percorrida, altitude_ft, em_solo, velocidade)

            agora_utc = datetime.now(timezone.utc).replace(second=0, microsecond=0)
            chegada_utc = agora_utc + timedelta(minutes=round(tempo_h * 60))
            agora_bsb = agora_utc.astimezone(FUSO_BRASILIA)

            linhas = [
                f"- **Indicativo:** {resultado['callsign'] or '—'}",
                f"- **Posição atual:** Lat {posicao[0]:.4f}, Lon {posicao[1]:.4f}",
                f"- **Altitude atual:** {'em solo' if em_solo else (f'{n(altitude_ft)} ft' if altitude_ft is not None else '—')}",
                f"- **Velocidade sobre o solo:** {f'{velocidade:.0f} km/h' if velocidade is not None else '—'}",
                f"- **Distância até o destino (linha reta):** {n(dist_restante)} km",
                f"- **Fase estimada:** {fase.title()}",
            ]
            if fase == "pousou":
                linhas.append(f"- A aeronave está no solo a {dist_restante:.1f} km de {destino}.")
            else:
                linhas += [
                    f"- **Tempo restante:** {formatar_duracao(tempo_h)}" + (" (considerando decolagem imediata)" if em_solo else ""),
                    f"- **ETA (Brasília):** {hora_com_dia(chegada_utc.astimezone(FUSO_BRASILIA), agora_bsb)}",
                    f"- **ETA (hora local, {tz_destino_str}):** {hora_com_dia(chegada_utc.astimezone(tz_destino), agora_bsb.astimezone(tz_destino))}",
                    f"- **ETA (UTC):** {chegada_utc.strftime('%H:%M')}",
                ]
            st.markdown("\n".join(linhas))
        else:
            st.warning(
                f"⚠️ Aeronave não encontrada em nenhuma fonte (pode estar desligada ou fora de cobertura). "
                f"Nova tentativa em {INTERVALO_NAO_ENCONTRADA_MS // 1000} segundos."
            )
            st.caption("Detalhes: " + " · ".join(falhas))

if rastrear:
    st_autorefresh(
        interval=INTERVALO_ENCONTRADA_MS if dados_validos else INTERVALO_NAO_ENCONTRADA_MS,
        limit=None, key="refresh",
    )


# ========================
# Mapa Interativo
# O st_folium ignora o fit_bounds do Folium: o enquadramento é feito com centro e zoom calculados.
# O `key` só muda quando origem, destino ou posição (arredondada a ~1 km) mudam, evitando recarregar o mapa.
# ========================
st.subheader("🗺️ Mapa do Voo")

pontos = [(lat1, lon1), (lat2, lon2)] + ([posicao] if posicao else [])
lat_min, lat_max = min(p_[0] for p_ in pontos), max(p_[0] for p_ in pontos)
lon_min, lon_max = min(p_[1] for p_ in pontos), max(p_[1] for p_ in pontos)
centro = [(lat_min + lat_max) / 2, (lon_min + lon_max) / 2]
extensao = max(lat_max - lat_min, (lon_max - lon_min) * 0.6, 0.05) * 1.4  # folga ao redor do trecho
zoom = int(max(2, min(12, log2(180 / extensao))))

mapa = folium.Map(location=centro, zoom_start=zoom, control_scale=True)
folium.Marker([lat1, lon1], popup=f"Origem: {origem}",
              icon=folium.Icon(color="green", icon="plane-departure", prefix="fa")).add_to(mapa)
folium.Marker([lat2, lon2], popup=f"Destino: {destino}",
              icon=folium.Icon(color="red", icon="plane-arrival", prefix="fa")).add_to(mapa)
folium.PolyLine([[lat1, lon1], [lat2, lon2]], color='blue', weight=3, dash_array='5, 5').add_to(mapa)

if posicao:
    folium.Marker(posicao, popup=f"Aeronave {icao24.upper()}",
                  icon=folium.Icon(color="blue", icon="plane", prefix="fa")).add_to(mapa)
    folium.PolyLine([posicao, [lat2, lon2]], color='orange', weight=2, dash_array='10, 5').add_to(mapa)

posicao_str = f"{posicao[0]:.2f}_{posicao[1]:.2f}" if posicao else "sem_posicao"
st_folium(
    mapa,
    center=centro,
    zoom=zoom,
    use_container_width=True,
    height=600,
    key=f"map_{origem}_{destino}_{posicao_str}",
    returned_objects=[],
)

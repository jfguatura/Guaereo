# Guaereo (Flight-Tracker)

Estimativa e acompanhamento de voos: https://flight-tracker.streamlit.app/

> Estimativa para planejamento. Não substitui o plano de voo oficial.

- `flight_tracker_app_echo.py`: app Streamlit (interface, rastreamento e mapa)
- `calculos.py`: modelo de perfil de voo e parâmetros das aeronaves

## Modelo de cálculo

O modelo e os parâmetros são os **mesmos** do site Estimativa de Tempo de Voo (https://jfguatura.github.io/estimativa_de_voo/).

Distância em linha reta (haversine) × **fator de rota de 1,05**, dividida em subida, cruzeiro e descida:

| Aeronave | Altitude | Subida | Cruzeiro | Descida |
|---|---|---|---|---|
| VC-1 (Airbus A319) | 35.000 ft | 1.500 ft/min a 500 km/h | 830 km/h | 1.800 ft/min a 600 km/h |
| VC-2 (Embraer E-190) | 37.000 ft | 2.200 ft/min a 480 km/h | 829 km/h | 1.800 ft/min a 580 km/h |
| KC-30 (Airbus A330) | 41.000 ft | 2.000 ft/min a 550 km/h | 870 km/h | 2.000 ft/min a 650 km/h |

Trechos curtos (sem cruzeiro) reduzem subida e descida proporcionalmente. O resultado é tempo em voo, sem táxi.

## Rastreamento

Fontes consultadas em sequência, com cache de 20 s: ADSB.lol → airplanes.live → OpenSky. Atualização a cada 60 s com a aeronave encontrada e nova tentativa a cada 30 s quando não encontrada.

Com a posição real, o app estima a fase (em solo, subida, cruzeiro ou descida) e o tempo restante; em cruzeiro usa a velocidade real sobre o solo. Avisa quando a aeronave está longe da rota escolhida.

## Rodar localmente

```
pip install -r requirements.txt
streamlit run flight_tracker_app_echo.py
```

No Streamlit Community Cloud a versão do Python é escolhida nas configurações do app (o `runtime.txt` não é usado lá).

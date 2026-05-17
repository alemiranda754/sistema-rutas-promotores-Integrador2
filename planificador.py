# planificador.py

import pandas as pd
import folium
from sklearn.cluster import KMeans
import random

def clusterizar_y_planificar(path_csv, n_promotores=5, visitas_diarias=5):
    df = pd.read_csv(path_csv, sep=";", encoding="latin1").dropna(subset=["Latitud", "Longitud"]).copy()

    # Clustering
    kmeans = KMeans(n_clusters=n_promotores, random_state=42)
    df["Promotor"] = kmeans.fit_predict(df[["Latitud", "Longitud"]])
    centroides = kmeans.cluster_centers_

    # Planificación sin repetir visitas en la misma semana
    df_planificado = planificar_rutas(df, n_promotores, visitas_diarias)
    return df_planificado, centroides

def planificar_rutas(df, n_promotores, visitas_diarias):
    dias_laborables = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado"]
    asignacion = []

    for promotor in range(n_promotores):
        tiendas = df[df["Promotor"] == promotor].copy().reset_index(drop=True)
        random.shuffle(tiendas.values.tolist())
        
        total_visitas_semanales = visitas_diarias * len(dias_laborables)
        max_pdv = min(len(tiendas), total_visitas_semanales * 4)  # máximo 4 semanas

        tiendas = tiendas.head(max_pdv)
        bloques_por_semana = [tiendas.iloc[i:i + total_visitas_semanales]
                              for i in range(0, len(tiendas), total_visitas_semanales)]

        for semana_idx, semana_tiendas in enumerate(bloques_por_semana):
            semana = semana_idx + 1
            i = 0
            for dia in dias_laborables:
                for _ in range(visitas_diarias):
                    if i < len(semana_tiendas):
                        row = semana_tiendas.iloc[i].copy()
                        row["Semana"] = semana
                        row["Dia"] = dia
                        row["Promotor"] = promotor
                        asignacion.append(row)
                        i += 1
    return pd.DataFrame(asignacion)

def generar_mapa(df, centroides, output_path="static/mapa.html"):
    colores = ['red', 'blue', 'green', 'orange', 'purple', 'darkred', 'cadetblue', 'lightgreen']

    m = folium.Map(location=[df["Latitud"].mean(), df["Longitud"].mean()], zoom_start=12)

    for _, row in df.iterrows():
        folium.Marker(
            location=[row["Latitud"], row["Longitud"]],
            popup=f"{row['Punto de Venta']}<br>Promotor {row['Promotor']}<br>{row['Dia']} - Semana {row['Semana']}",
            icon=folium.Icon(color=colores[int(row['Promotor']) % len(colores)])
        ).add_to(m)

    # Centroides
    for i, (lat, lon) in enumerate(centroides):
        folium.Marker(
            location=[lat, lon],
            popup=f'Centroide Promotor {i}',
            icon=folium.Icon(color='black', icon='star')
        ).add_to(m)

    m.save(output_path)

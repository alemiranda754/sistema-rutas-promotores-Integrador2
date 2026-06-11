# planificador.py

import pandas as pd
import folium
import random
from sklearn.cluster import KMeans
from models import db, PDV, Promotor, RutaPlanificada
from ml.tsp_solver import resolver_tsp

def clusterizar_y_planificar_db(n_promotores=5, visitas_diarias=5, semana_planificar=1):
    """
    Realiza la planificación leyendo de la base de datos PostgreSQL,
    aplica K-Means para segmentar y TSP para ordenar, y guarda el resultado.
    """
    # 1. Obtener PDVs y Promotores activos desde la Base de Datos
    pdvs_db = PDV.query.filter_by(activo=True).all()
    promotores_db = Promotor.query.filter_by(activo=True).limit(n_promotores).all()
    
    if not pdvs_db or not promotores_db:
        return pd.DataFrame(), []
        
    n_promotores_efectivo = len(promotores_db)
    
    # Convertir PDVs a DataFrame para el clustering
    pdv_data = []
    for p in pdvs_db:
        pdv_data.append({
            "id": p.id,
            "Punto de Venta": p.nombre,
            "Latitud": p.latitud,
            "Longitud": p.longitud,
            "Dirección": p.direccion
        })
    df = pd.DataFrame(pdv_data)
    
    # 2. Clustering con K-Means
    coords = df[["Latitud", "Longitud"]]
    kmeans = KMeans(n_clusters=n_promotores_efectivo, random_state=42)
    df["Promotor_Cluster"] = kmeans.fit_predict(coords)
    centroides = kmeans.cluster_centers_
    
    # Mapear los índices de cluster de K-Means a los IDs de los promotores reales
    mapa_promotores = {i: prom.id for i, prom in enumerate(promotores_db)}
    df["Promotor_Id"] = df["Promotor_Cluster"].map(mapa_promotores)
    
    # 3. Planificar rutas aplicando el solucionador TSP
    df_planificado = planificar_rutas_tsp(df, promotores_db, visitas_diarias, semana_planificar)
    
    # 4. Guardar los resultados en la base de datos (RutaPlanificada)
    guardar_planificacion_db(df_planificado, promotores_db, semana_planificar)
    
    return df_planificado, centroides


def planificar_rutas_tsp(df, promotores, visitas_diarias, semana_planificar):
    dias_laborables = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado"]
    asignacion = []
    
    for prom_idx, promotor in enumerate(promotores):
        # Filtrar puntos de venta asignados a este promotor
        tiendas = df[df["Promotor_Id"] == promotor.id].copy().reset_index(drop=True)
        if tiendas.empty:
            continue
            
        total_visitas_semanales = visitas_diarias * len(dias_laborables)
        # Limitar al máximo de visitas semanales antes de calcular el TSP para optimizar el rendimiento
        tiendas = tiendas.head(total_visitas_semanales).copy().reset_index(drop=True)
            
        # Obtener coordenadas para el TSP
        locations = list(zip(tiendas["Latitud"], tiendas["Longitud"]))
        
        # Si hay más de 2 puntos, aplicar TSP real para ordenarlos óptimamente
        if len(locations) > 2:
            try:
                tsp_route = resolver_tsp(locations)
                unique_route = []
                for idx in tsp_route:
                    if idx not in unique_route and idx < len(tiendas):
                        unique_route.append(idx)
                # Reordenar según el itinerario óptimo
                tiendas = tiendas.iloc[unique_route].copy().reset_index(drop=True)
            except Exception as e:
                print(f"[-] Error al calcular TSP para promotor {promotor.nombre}: {e}")
                # Fallback al orden aleatorio en caso de error
                tiendas = tiendas.sample(frac=1, random_state=42).reset_index(drop=True)
        else:
            tiendas = tiendas.sample(frac=1, random_state=42).reset_index(drop=True)
        
        i = 0
        for dia in dias_laborables:
            for orden_visita in range(visitas_diarias):
                if i < len(tiendas):
                    row = tiendas.iloc[i].copy()
                    row["Semana"] = semana_planificar
                    row["Dia"] = dia
                    row["Orden"] = orden_visita + 1
                    row["Promotor_Nombre"] = promotor.nombre
                    asignacion.append(row)
                    i += 1
                    
    return pd.DataFrame(asignacion)


def guardar_planificacion_db(df_planificado, promotores, semana_planificar):
    """
    Elimina la planificación previa de la semana seleccionada para los promotores indicados
    e inserta los nuevos registros.
    """
    try:
        promotor_ids = [p.id for p in promotores]
        
        # Eliminar registros antiguos de la misma semana
        RutaPlanificada.query.filter(
            RutaPlanificada.semana == semana_planificar,
            RutaPlanificada.promotor_id.in_(promotor_ids)
        ).delete(synchronize_session=False)
        
        # Insertar nuevas asignaciones
        for _, row in df_planificado.iterrows():
            nueva_ruta = RutaPlanificada(
                promotor_id=int(row["Promotor_Id"]),
                pdv_id=int(row["id"]),
                semana=semana_planificar,
                dia=row["Dia"],
                orden=int(row["Orden"])
            )
            db.session.add(nueva_ruta)
            
        db.session.commit()
        print(f"[+] Éxito: Planificación para la semana {semana_planificar} guardada en BD.")
    except Exception as e:
        db.session.rollback()
        print(f"[-] Error guardando planificación en BD: {e}")


def generar_mapa(df, centroides, output_path="static/mapa.html"):
    colores = ['red', 'blue', 'green', 'orange', 'purple', 'darkred', 'cadetblue', 'lightgreen']
    
    if df.empty:
        # Mapa por defecto centrado en Lima si no hay datos
        m = folium.Map(location=[-12.046374, -77.042793], zoom_start=12)
        m.save(output_path)
        return
        
    m = folium.Map(location=[df["Latitud"].mean(), df["Longitud"].mean()], zoom_start=12)
    
    # Dibujar marcadores de PDVs
    for _, row in df.iterrows():
        folium.Marker(
            location=[row["Latitud"], row["Longitud"]],
            popup=f"<b>{row['Punto de Venta']}</b><br>Promotor: {row['Promotor_Nombre']}<br>{row['Dia']} - Orden: {row['Orden']}",
            icon=folium.Icon(color=colores[int(row.get('Promotor_Cluster', 0)) % len(colores)])
        ).add_to(m)
        
    # Dibujar los centroides de K-Means
    for i, (lat, lon) in enumerate(centroides):
        folium.Marker(
            location=[lat, lon],
            popup=f'Centroide Zona Promotor {i}',
            icon=folium.Icon(color='black', icon='star')
        ).add_to(m)
        
    m.save(output_path)


# Mantener compatibilidad con el código anterior por si acaso
def clusterizar_y_planificar(path_csv, n_promotores=5, visitas_diarias=5):
    """
    Función de compatibilidad que lee directamente del CSV si la base de datos no se usa.
    """
    df = pd.read_csv(path_csv, sep=";", encoding="latin1").dropna(subset=["Latitud", "Longitud"]).copy()
    
    # Adaptar coordenadas lat/lon con coma decimal
    df["Latitud"] = df["Latitud"].astype(str).str.replace(",", ".").astype(float)
    df["Longitud"] = df["Longitud"].astype(str).str.replace(",", ".").astype(float)
    
    kmeans = KMeans(n_clusters=n_promotores, random_state=42)
    df["Promotor_Cluster"] = kmeans.fit_predict(df[["Latitud", "Longitud"]])
    centroides = kmeans.cluster_centers_
    
    # Crear perfil de promotores ficticios
    class FakePromotor:
        def __init__(self, id, nombre):
            self.id = id
            self.nombre = nombre
            
    fake_promotores = [FakePromotor(i, f"Promotor {i}") for i in range(n_promotores)]
    df["Promotor_Id"] = df["Promotor_Cluster"]
    
    df_planificado = planificar_rutas_tsp(df, fake_promotores, visitas_diarias, 1)
    return df_planificado, centroides

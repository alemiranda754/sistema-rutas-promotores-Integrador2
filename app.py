import os
import sys
import hashlib
import pandas as pd
from flask import Flask, render_template, request, redirect, url_for, flash, send_file
from flask_login import LoginManager, login_user, logout_user, login_required, current_user

# Hash SHA-256 de la contraseña requerida para iniciar el servidor
ACCESS_KEY_HASH = "88a082fe69ad460145094456f9c42d8b9491156a7c49615905064daa2626384d"

# Validación de seguridad en el arranque
access_key = os.environ.get("ACCESS_KEY", "")
user_hash = hashlib.sha256(access_key.encode("utf-8")).hexdigest()

if user_hash != ACCESS_KEY_HASH:
    print("\n" + "="*80)
    print("[-] ERROR CRÍTICO: La clave ACCESS_KEY es incorrecta o no fue proporcionada.")
    print("[-] Para iniciar la aplicación, debe proveer la clave correcta.")
    print("="*80 + "\n")
    sys.exit(1)

app = Flask(__name__)

# Configuración de Logs (Consola y Archivo)
import logging
logging.basicConfig(level=logging.INFO)
os.makedirs("logs", exist_ok=True)
file_handler = logging.FileHandler("logs/app.log", encoding="utf-8")
file_handler.setLevel(logging.INFO)
file_handler.setFormatter(logging.Formatter('[%(asctime)s] %(levelname)s: %(message)s'))
app.logger.addHandler(file_handler)

# Configuración de Base de Datos y Sesiones (SQLAlchemy & Flask-Login)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "algo_secreto_super_seguro_2026")
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get("DATABASE_URL", "sqlite:///rutas.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

# Inicializar Base de Datos
from models import db, Usuario, PDV, Promotor, Ausencia, RutaPlanificada
db.init_app(app)

# Inicializar Administrador de Sesiones (Login)
login_manager = LoginManager()
login_manager.login_view = 'login'
login_manager.init_app(app)

@login_manager.user_loader
def load_user(user_id):
    return Usuario.query.get(int(user_id))

# Crear tablas automáticamente al arrancar si no existen
with app.app_context():
    db.create_all()


def calcular_distancia_total_rutas():
    """
    Calcula la distancia geodésica acumulada de las rutas planificadas 
    en la semana 1 utilizando las coordenadas de los PDVs ordenados por ruta.
    """
    rutas_planificadas = db.session.query(
        RutaPlanificada, Promotor, PDV
    ).join(Promotor, RutaPlanificada.promotor_id == Promotor.id)\
     .join(PDV, RutaPlanificada.pdv_id == PDV.id)\
     .filter(RutaPlanificada.semana == 1)\
     .all()
     
    # Agrupar coordenadas por (promotor, día) para calcular trayectos individuales
    por_grupo = {}
    for r, prom, pdv in rutas_planificadas:
        key = (prom.id, r.dia)
        if key not in por_grupo:
            por_grupo[key] = []
        por_grupo[key].append((r.orden, pdv.latitud, pdv.longitud))
        
    distancia_total = 0.0
    from geopy.distance import geodesic
    for key, puntos in por_grupo.items():
        puntos_ordenados = sorted(puntos, key=lambda x: x[0])
        for i in range(len(puntos_ordenados) - 1):
            p1 = (puntos_ordenados[i][1], puntos_ordenados[i][2])
            p2 = (puntos_ordenados[i+1][1], puntos_ordenados[i+1][2])
            try:
                distancia_total += geodesic(p1, p2).kilometers
            except Exception:
                pass
                
    return round(distancia_total, 2)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
        
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        
        usuario = Usuario.query.filter_by(email=email).first()
        if usuario and usuario.check_password(password):
            login_user(usuario)
            return redirect(url_for('index'))
        else:
            flash("Credenciales incorrectas. Verifique su correo institucional y contraseña.")
            
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

@app.route('/upload_pdv', methods=['POST'])
@login_required
def upload_pdv():
    if current_user.rol not in ['admin', 'analista']:
        flash("Acceso denegado: No tiene permisos para importar archivos.")
        return redirect(url_for('index'))
        
    file = request.files.get('file')
    if not file or file.filename == '':
        flash("No se seleccionó ningún archivo.")
        return redirect(url_for('index'))
        
    try:
        filename = file.filename
        if filename.endswith('.csv'):
            df = pd.read_csv(file, sep=';', encoding='latin1')
        elif filename.endswith(('.xls', '.xlsx')):
            df = pd.read_excel(file)
        else:
            flash("Error: Formato no soportado. Suba un archivo CSV o Excel.")
            return redirect(url_for('index'))
            
        df = df.dropna(subset=["Latitud", "Longitud"])
        
        nuevos = 0
        for _, row in df.iterrows():
            nombre = row.get("Punto de Venta")
            if not nombre:
                continue
                
            lat = float(str(row["Latitud"]).replace(",", "."))
            lon = float(str(row["Longitud"]).replace(",", "."))
            
            # Evitar duplicados exactos
            pdv_existente = PDV.query.filter_by(nombre=nombre, latitud=lat, longitud=lon).first()
            if not pdv_existente:
                distrito = row.get("Distrito", "")
                zona = row.get("Zona", "")
                direccion = f"{nombre} - {distrito}, {zona}"
                
                pdv = PDV(
                    nombre=nombre,
                    latitud=lat,
                    longitud=lon,
                    direccion=direccion,
                    prioridad='media'
                )
                db.session.add(pdv)
                nuevos += 1
                
        db.session.commit()
        flash(f"¡Carga masiva completada! Se importaron {nuevos} puntos de venta con éxito.")
    except Exception as e:
        db.session.rollback()
        flash(f"Error al procesar el archivo: {str(e)}")
        
    return redirect(url_for('index'))

@app.route('/delete_route/<int:ruta_id>')
@login_required
def delete_route(ruta_id):
    if current_user.rol not in ['admin', 'analista']:
        flash("Acceso denegado: No tiene permisos para modificar rutas.")
        return redirect(url_for('index'))
        
    ruta = RutaPlanificada.query.get_or_404(ruta_id)
    promotor_id = ruta.promotor_id
    dia = ruta.dia
    semana = ruta.semana
    
    db.session.delete(ruta)
    
    # Reordenar las visitas restantes de ese promotor ese día
    restantes = RutaPlanificada.query.filter_by(
        promotor_id=promotor_id, dia=dia, semana=semana
    ).order_by(RutaPlanificada.orden).all()
    
    for idx, r in enumerate(restantes):
        r.orden = idx + 1
        
    db.session.commit()
    flash("Visita eliminada de la planificación y orden reajustado.")
    return redirect(url_for('index'))

@app.route('/move_route/<int:ruta_id>/<direction>')
@login_required
def move_route(ruta_id, direction):
    if current_user.rol not in ['admin', 'analista']:
        flash("Acceso denegado: No tiene permisos para modificar rutas.")
        return redirect(url_for('index'))
        
    ruta = RutaPlanificada.query.get_or_404(ruta_id)
    promotor_id = ruta.promotor_id
    dia = ruta.dia
    semana = ruta.semana
    orden = ruta.orden
    
    if direction == "up":
        # Intercambiar con el anterior (orden - 1)
        otro = RutaPlanificada.query.filter_by(
            promotor_id=promotor_id, dia=dia, semana=semana, orden=orden - 1
        ).first()
        if otro:
            ruta.orden = orden - 1
            otro.orden = orden
    elif direction == "down":
        # Intercambiar con el siguiente (orden + 1)
        otro = RutaPlanificada.query.filter_by(
            promotor_id=promotor_id, dia=dia, semana=semana, orden=orden + 1
        ).first()
        if otro:
            ruta.orden = orden + 1
            otro.orden = orden
            
    db.session.commit()
    return redirect(url_for('index'))

@app.route('/add_route', methods=['POST'])
@login_required
def add_route():
    if current_user.rol not in ['admin', 'analista']:
        flash("Acceso denegado: No tiene permisos para modificar rutas.")
        return redirect(url_for('index'))
        
    try:
        promotor_idx = int(request.form.get("promotor_idx"))
        pdv_id = int(request.form.get("pdv_id"))
        dia = request.form.get("dia")
        
        # Obtener promotores activos
        promotores_activos = Promotor.query.filter_by(activo=True).all()
        if promotor_idx >= len(promotores_activos):
            flash("Error: Promotor no encontrado.")
            return redirect(url_for('index'))
            
        promotor = promotores_activos[promotor_idx]
        
        # Validación de regla de negocio: Máximo 6 visitas diarias
        visitas_hoy = RutaPlanificada.query.filter_by(
            promotor_id=promotor.id, dia=dia, semana=1
        ).count()
        
        if visitas_hoy >= 6:
            flash("Error de regla de negocio: Se superó el límite de visitas diarias permitidas (máximo 6 visitas).")
            return redirect(url_for('index'))
            
        # Insertar nueva visita al final
        nueva_visita = RutaPlanificada(
            promotor_id=promotor.id,
            pdv_id=pdv_id,
            semana=1,
            dia=dia,
            orden=visitas_hoy + 1
        )
        db.session.add(nueva_visita)
        db.session.commit()
        flash(f"PDV agregado correctamente a la ruta del Promotor {promotor_idx} el {dia}.")
    except Exception as e:
        db.session.rollback()
        flash(f"Error al agregar visita: {str(e)}")
        
    return redirect(url_for('index'))


@app.route('/export_routes/excel')
@login_required
def export_routes_excel():
    # Consultar las rutas de la BD
    rutas_planificadas = db.session.query(
        RutaPlanificada, Promotor, PDV
    ).join(Promotor, RutaPlanificada.promotor_id == Promotor.id)\
     .join(PDV, RutaPlanificada.pdv_id == PDV.id)\
     .filter(RutaPlanificada.semana == 1)\
     .order_by(Promotor.nombre, RutaPlanificada.dia, RutaPlanificada.orden)\
     .all()
     
    data = []
    for r, prom, pdv in rutas_planificadas:
        data.append({
            'Promotor': prom.nombre,
            'Semana Planificada': r.semana,
            'Día de Visita': r.dia,
            'N° Visita Diaria': r.orden,
            'Punto de Venta (PDV)': pdv.nombre,
            'Dirección Completa': pdv.direccion
        })
        
    df = pd.DataFrame(data)
    
    # Crear buffer y exportar
    import io
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Rutas Planificadas')
    output.seek(0)
    
    return send_file(
        output,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        as_attachment=True,
        download_name='Rutas_Planificadas_Semana1.xlsx'
    )


@app.route('/', methods=["GET", "POST"])
@login_required
def index():
    # Asegurar que existan promotores y PDVs sembrados en la BD
    if Promotor.query.count() == 0 or PDV.query.count() == 0:
        from seed import seed_database
        seed_database()
        
    promotores = int(request.form.get("promotores", 5))
    visitas = int(request.form.get("visitas", 5))

    from planificador import clusterizar_y_planificar_db, generar_mapa

    if request.method == "POST":
        # Ejecutar planificación inteligente en base de datos
        df, centroides = clusterizar_y_planificar_db(promotores, visitas, semana_planificar=1)
        generar_mapa(df, centroides)
    else:
        # Si es GET, ver si hay rutas previas en la base de datos
        rutas_db = RutaPlanificada.query.filter_by(semana=1).count()
        if rutas_db == 0:
            # Si no hay, generar una inicial por defecto
            df, centroides = clusterizar_y_planificar_db(promotores, visitas, semana_planificar=1)
            generar_mapa(df, centroides)
        else:
            # Si ya hay, recalculamos mapa/ruta para consistencia visual
            df, centroides = clusterizar_y_planificar_db(promotores, visitas, semana_planificar=1)
            generar_mapa(df, centroides)

    # Recuperar de la base de datos para mostrar en la tabla web
    rutas_planificadas = db.session.query(
        RutaPlanificada, Promotor, PDV
    ).join(Promotor, RutaPlanificada.promotor_id == Promotor.id)\
     .join(PDV, RutaPlanificada.pdv_id == PDV.id)\
     .filter(RutaPlanificada.semana == 1)\
     .order_by(Promotor.nombre, RutaPlanificada.dia, RutaPlanificada.orden)\
     .all()

    tabla = []
    # Días para ordenar correctamente en la visualización
    orden_dias = {"Lunes": 1, "Martes": 2, "Miércoles": 3, "Jueves": 4, "Viernes": 5, "Sábado": 6}
    
    for ruta, promotor, pdv in rutas_planificadas:
        tabla.append({
            'Ruta_Id': ruta.id,
            'Promotor': promotor.nombre.replace("Promotor ", ""), # "0", "1", "2"...
            'Semana': ruta.semana,
            'Dia': ruta.dia,
            'Punto de Venta': pdv.nombre,
            'Orden': ruta.orden,
            'Dia_Num': orden_dias.get(ruta.dia, 7)
        })
        
    # Ordenar la tabla por Promotor, Semana, Día de la semana y Orden
    tabla = sorted(tabla, key=lambda x: (x['Promotor'], x['Semana'], x['Dia_Num'], x['Orden']))

    # Recuperar todos los PDVs para el desplegable de asignación manual
    todos_pdvs = PDV.query.order_by(PDV.nombre).all()

    # Calcular KPIs de distancia (TSP) y CO2 ahorrado
    total_km = calcular_distancia_total_rutas()
    km_manual = total_km * 1.25 # Suposición de ineficiencia de ruta manual (25% más larga)
    co2_saved = round((km_manual - total_km) * 0.12, 2) # 0.12 kg de CO2 por km ahorrado

    return render_template(
        "index.html",
        tabla=tabla,
        promotores=promotores,
        visitas=visitas,
        todos_pdvs=todos_pdvs,
        total_km=total_km,
        co2_saved=co2_saved
    )

if __name__ == '__main__':
    import os
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", 5000))
    app.run(host=host, port=port, debug=True)

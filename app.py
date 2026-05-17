# app.py
from flask import Flask, render_template, request
from planificador import clusterizar_y_planificar, generar_mapa

app = Flask(__name__)

@app.route('/', methods=["GET", "POST"])
def index():
    promotores = int(request.form.get("promotores", 5))
    visitas = int(request.form.get("visitas", 5))

    df, centroides = clusterizar_y_planificar("data/pdv.csv", promotores, visitas)
    generar_mapa(df, centroides)

    tabla = df.sort_values(by=["Promotor", "Semana", "Dia"]).to_dict(orient="records")

    return render_template(
        "index.html",
        tabla=tabla,
        promotores=promotores,
        visitas=visitas
    )

if __name__ == '__main__':
    app.run(debug=True)

import math
import flet as ft
import flet.canvas as cv
from logica import analizar_curva


def main(page: ft.Page):
    page.title = "Trazador de Curvas"
    page.scroll = ft.ScrollMode.AUTO
    page.bgcolor = "#1B2838"
    page.padding = 12

    x_min, x_max = -6.0, 6.0
    estado = {
        "puntos": [],
        "y_min": -6.0,
        "y_max": 6.0,
    }

    visor = ft.TextField(
        value="x³ - 4x + 2",
        prefix=ft.Text("f(x) = ", size=18, color="#111827"),
        read_only=True,
        bgcolor="#FFFFFF",
        color="#111827",
        border_radius=10,
        text_size=18,
    )

    lienzo = cv.Canvas(width=360, height=270)

    def crear_tarjeta(titulo: str, inicial: str = "—"):
        txt = ft.Text(inicial, color="#E5E7EB", size=13)
        tarjeta = ft.Container(
            bgcolor="#25374D",
            border_radius=12,
            padding=12,
            expand=True,
            content=ft.Column(
                spacing=4,
                controls=[
                    ft.Text(f"✓ {titulo}", color="#7DD3FC", size=14, weight=ft.FontWeight.BOLD),
                    txt,
                ],
            ),
        )
        return tarjeta, txt

    t_dom, v_dom = crear_tarjeta("Dominio")
    t_sim, v_sim = crear_tarjeta("Simetría")
    t_int, v_int = crear_tarjeta("Interceptos")
    t_mon, v_mon = crear_tarjeta("Monotonía")
    t_con, v_con = crear_tarjeta("Concavidad")
    t_cri, v_cri = crear_tarjeta("Puntos Críticos")
    t_inf, v_inf = crear_tarjeta("Puntos de Inflexión")
    t_asi, v_asi = crear_tarjeta("Asíntotas")

    def insertar(token: str):
        visor.value = (visor.value or "") + token
        visor.update()

    def borrar_uno(e):
        actual = visor.value or ""
        visor.value = actual[:-1]
        visor.update()

    def limpiar_todo(e):
        visor.value = ""
        visor.update()

    def calcular_rango_y(puntos):
        valores_y = [p[1] for p in puntos if p is not None]
        if not valores_y:
            return -6.0, 6.0
        y_lo = min(valores_y)
        y_hi = max(valores_y)
        if abs(y_hi - y_lo) < 1e-6:
            return y_lo - 3.0, y_hi + 3.0
        margen = (y_hi - y_lo) * 0.15
        return y_lo - margen, y_hi + margen

    def a_pantalla(xv: float, yv: float, w: float, h: float):
        y_lo, y_hi = estado["y_min"], estado["y_max"]
        px = ((xv - x_min) / (x_max - x_min)) * w
        py = h - ((yv - y_lo) / (y_hi - y_lo)) * h
        return px, py

    def dibujar_grafica():
        w = lienzo.width or 360
        h = lienzo.height or 270
        y_lo, y_hi = estado["y_min"], estado["y_max"]
        shapes = [cv.Rect(0, 0, w, h, paint=ft.Paint(color="#FFFFFF"))]

        paso_x = max(1, int((x_max - x_min) / 10))
        gx = int(x_min)
        while gx <= int(x_max):
            px, _ = a_pantalla(gx, 0, w, h)
            shapes.append(cv.Line(px, 0, px, h, paint=ft.Paint(color="#E5E7EB", stroke_width=1)))
            gx += paso_x

        paso_y = max(1.0, round((y_hi - y_lo) / 8.0, 1))
        gy = math.floor(y_lo / paso_y) * paso_y
        while gy <= y_hi:
            _, py = a_pantalla(0, gy, w, h)
            shapes.append(cv.Line(0, py, w, py, paint=ft.Paint(color="#E5E7EB", stroke_width=1)))
            gy += paso_y

        _, py0 = a_pantalla(0, 0, w, h)
        px0, _ = a_pantalla(0, 0, w, h)
        if 0 <= py0 <= h:
            shapes.append(cv.Line(0, py0, w, py0, paint=ft.Paint(color="#111827", stroke_width=1.8)))
        if 0 <= px0 <= w:
            shapes.append(cv.Line(px0, 0, px0, h, paint=ft.Paint(color="#111827", stroke_width=1.8)))

        pts = estado["puntos"]
        for i in range(1, len(pts)):
            p1, p2 = pts[i - 1], pts[i]
            if p1 is not None and p2 is not None:
                x1, y1 = a_pantalla(p1[0], p1[1], w, h)
                x2, y2 = a_pantalla(p2[0], p2[1], w, h)
                shapes.append(
                    cv.Line(x1, y1, x2, y2, paint=ft.Paint(color="#2563EB", stroke_width=2.5))
                )

        lienzo.shapes = shapes

    def ejecutar_analisis(e=None):
        try:
            res = analizar_curva(visor.value or "", x_min, x_max)
            estado["puntos"] = res["puntos"]
            estado["y_min"], estado["y_max"] = calcular_rango_y(res["puntos"])
            v_dom.value = res["dominio"]
            v_sim.value = res["simetria"]
            v_int.value = res["interceptos"]
            v_mon.value = res["monotonia"]
            v_con.value = res["concavidad"]
            v_cri.value = res["criticos"]
            v_inf.value = res["inflexion"]
            v_asi.value = res["asintotas"]
        except Exception as err:
            estado["puntos"] = []
            estado["y_min"], estado["y_max"] = -6.0, 6.0
            v_dom.value = f"Revisa la expresión: {err}"
        dibujar_grafica()
        page.update()

    def tecla(texto: str, bg: str = "#334155", fg: str = "#FFFFFF", on_click=None):
        return ft.Button(
            texto,
            expand=True,
            style=ft.ButtonStyle(
                bgcolor=bg,
                color=fg,
                shape=ft.RoundedRectangleBorder(radius=8),
                padding=ft.Padding.symmetric(vertical=8, horizontal=4), 
            ),
            on_click=on_click or (lambda e, t=texto: insertar(t)),
        )

    teclado = ft.Column(
        spacing=5,
        controls=[
            ft.Row([tecla("x"), tecla("x²"), tecla("x³"), tecla("^"), tecla("√("), tecla("abs(")]),
            ft.Row([tecla("sen("), tecla("cos("), tecla("tan("), tecla("ln("), tecla("log("), tecla("e^(")]),
            ft.Row([tecla("arcsen("), tecla("arccos("), tecla("arctan("), tecla("π"), tecla("e"), tecla("("), tecla(")")]),
            ft.Row([tecla("7"), tecla("8"), tecla("9"), tecla("/"), tecla("+"), tecla("CLR", bg="#475569", on_click=limpiar_todo)]),
            ft.Row([tecla("4"), tecla("5"), tecla("6"), tecla("*"), tecla("-"), tecla("DEL", bg="#DC2626", on_click=borrar_uno)]),
            ft.Row([tecla("1"), tecla("2"), tecla("3"), tecla("0"), tecla("."), tecla("GO", bg="#D97706", on_click=ejecutar_analisis)]),
        ],
    )

    page.add(
        ft.Text("Trazador de Curvas", color="#FFFFFF", size=20, weight=ft.FontWeight.BOLD),
        visor,
        teclado,
        ft.Container(
            border_radius=12,
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
            content=lienzo,
        ),
        ft.Text("Propiedades de la Curva", color="#FFFFFF", size=17, weight=ft.FontWeight.BOLD),
        ft.Row([t_dom, t_sim]),
        ft.Row([t_int, t_mon]),
        ft.Row([t_con, t_cri]),
        ft.Row([t_inf, t_asi]),
    )

    ejecutar_analisis()


if __name__ == "__main__":
    ft.run(main)
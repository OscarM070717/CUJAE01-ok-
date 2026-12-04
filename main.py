import json
import math
import os
import threading

import flet as ft
import flet.canvas as cv

from logica import analizar_curva, crear_trazador


ARCHIVO_HISTORIAL = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "historial.json"
)
MAX_HISTORIAL = 15
ANCHO_MIN, ANCHO_MAX = 0.2, 2000.0  # ancho permitido de la ventana en X

# Teclas del teclado físico que insertan un texto directamente.
TECLAS_DIRECTAS = {
    "Numpad Add": "+",
    "Numpad Subtract": "-",
    "Numpad Multiply": "*",
    "Numpad Divide": "/",
    "Numpad Decimal": ".",
    "Space": " ",
    **{f"Numpad {d}": str(d) for d in range(10)},
}
# Combinaciones con Shift en distribución de teclado estadounidense.
SHIFT_US = {"9": "(", "0": ")", "6": "^", "8": "*", "=": "+"}
CARACTERES_PERMITIDOS = "0123456789.+-*/^(), "


def paso_bonito(rango: float, objetivo: int = 8) -> float:
    """Paso de cuadrícula 1, 2 o 5 × 10^k para unas ~`objetivo` divisiones."""
    if not math.isfinite(rango) or rango <= 0:
        return 1.0
    crudo = rango / objetivo
    magnitud = 10 ** math.floor(math.log10(crudo))
    for m in (1, 2, 5, 10):
        if crudo <= m * magnitud:
            return m * magnitud
    return 10 * magnitud


def fmt_eje(v: float) -> str:
    v = round(v, 10)
    if v == 0:
        return "0"
    return f"{v:g}"


def fmt_num(v: float) -> str:
    r = round(v, 3)
    return "0" if r == 0 else f"{r:g}"


# --- Lectura tolerante de eventos de gestos (cambia entre versiones de Flet) ---
def pos_local(e):
    p = getattr(e, "local_position", None)
    if p is not None:
        return p.x, p.y
    return getattr(e, "local_x", 0.0), getattr(e, "local_y", 0.0)


def delta_local(e):
    d = getattr(e, "local_delta", None)
    if d is not None:
        return d.x, d.y
    return getattr(e, "delta_x", 0.0), getattr(e, "delta_y", 0.0)


def delta_scroll(e):
    d = getattr(e, "scroll_delta", None)
    if d is not None:
        return d.y
    return getattr(e, "scroll_delta_y", 0.0)


def cargar_historial():
    try:
        with open(ARCHIVO_HISTORIAL, "r", encoding="utf-8") as fh:
            datos = json.load(fh)
        return [str(d) for d in datos if str(d).strip()][:MAX_HISTORIAL]
    except Exception:
        return []


def guardar_historial(lista):
    try:
        with open(ARCHIVO_HISTORIAL, "w", encoding="utf-8") as fh:
            json.dump(lista, fh, ensure_ascii=False)
    except Exception:
        pass  # p. ej. carpeta de solo lectura en el móvil: se usa solo en memoria


def main(page: ft.Page):
    page.title = "Curvae"
    page.bgcolor = "#1B2838"
    page.padding = 12

    def alto_para(ancho: float) -> float:
        """Lienzo casi cuadrado para que las pendientes se aprecien bien."""
        return max(250.0, min(ancho * 0.95, 440.0))

    ancho_inicial = max(200, (getattr(page, "width", None) or 384) - 2 * 12)
    alto_lienzo = alto_para(ancho_inicial)

    estado = {
        "x_min": -6.0,
        "x_max": 6.0,
        "y_min": -6.0,
        "y_max": 6.0,
        "y_centro": 0.0,
        "manual": False,  # True cuando el usuario hizo zoom o arrastró
        "puntos": [],
        "marcas": {},
        "sel": None,  # punto tocado (x, y) o (x, None)
        "trazador": None,
        "ancho": ancho_inicial,
        "alto": alto_lienzo,
        "ocupado": False,
        "pendiente": False,
        "campo_activo": False,  # un campo de rango tiene el foco
        "teclado_visible": True,
        "pestana": "123",
        "texto_crudo": "x³ - 4x + 2",
        "cursor": len("x³ - 4x + 2"),
        "ans": "0",
        "historial": cargar_historial(),
    }

    def renderizar_visor():
        txt = estado["texto_crudo"]
        pos = max(0, min(estado["cursor"], len(txt)))
        estado["cursor"] = pos
        if estado["teclado_visible"]:
            visor.value = txt[:pos] + "│" + txt[pos:]
        else:
            visor.value = txt

    visor = ft.TextField(
        value="x³ - 4x + 2│",
        prefix=ft.Text("f(x) = ", size=17, color="#111827", weight=ft.FontWeight.BOLD),
        read_only=True,
        bgcolor="#FFFFFF",
        color="#111827",
        border_radius=12,
        text_size=18,
        expand=True,
    )

    btn_toggle_teclado = ft.IconButton(
        icon=ft.Icons.KEYBOARD_ARROW_DOWN,
        icon_color="#FFFFFF",
        bgcolor="#25374D",
        tooltip="Ocultar / mostrar teclado",
    )

    indicador = ft.Row(
        visible=False,
        spacing=8,
        controls=[
            ft.ProgressRing(width=16, height=16, stroke_width=2, color="#7DD3FC"),
            ft.Text("Calculando…", color="#CBD5E1", size=13),
        ],
    )

    # ------------------------------------------------------------------
    # Lienzo adaptable al ancho disponible
    # ------------------------------------------------------------------
    def al_redimensionar_lienzo(e):
        ancho = getattr(e, "width", None)
        cambio = False
        if ancho and abs(ancho - estado["ancho"]) > 1:
            estado["ancho"] = ancho
            estado["alto"] = alto_para(ancho)
            lienzo.height = estado["alto"]
            caja_lienzo.height = estado["alto"]
            cambio = True
        if cambio:
            estado["y_min"], estado["y_max"] = calcular_rango_y(
                estado["puntos"], estado["marcas"]
            )
            dibujar_grafica()
            lienzo.update()

    lienzo = cv.Canvas(
        width=ancho_inicial,
        height=alto_lienzo,
        expand=True,
        on_resize=al_redimensionar_lienzo,
        resize_interval=80,
    )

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
    valores_tarjetas = [v_dom, v_sim, v_int, v_mon, v_con, v_cri, v_inf, v_asi]

    teclado_panel = ft.Container(
        bgcolor="#16202C",
        border_radius=14,
        padding=8,
        visible=True,
    )

    # ------------------------------------------------------------------
    # Secciones plegables: paso a paso e historial e datos 
    # ------------------------------------------------------------------
    def seccion_plegable(titulo: str, contenido: ft.Control, abierta: bool = False):
        icono = ft.Icon(
            ft.Icons.EXPAND_LESS if abierta else ft.Icons.EXPAND_MORE,
            color="#7DD3FC",
        )
        cuerpo = ft.Container(content=contenido, visible=abierta, padding=ft.Padding.only(top=6))

        def alternar(e):
            cuerpo.visible = not cuerpo.visible
            icono.icon = ft.Icons.EXPAND_LESS if cuerpo.visible else ft.Icons.EXPAND_MORE
            cuerpo.update()
            icono.update()

        cabecera = ft.Container(
            on_click=alternar,
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Text(titulo, color="#7DD3FC", size=15, weight=ft.FontWeight.BOLD),
                    icono,
                ],
            ),
        )
        return ft.Container(
            bgcolor="#25374D",
            border_radius=12,
            padding=12,
            content=ft.Column(spacing=0, controls=[cabecera, cuerpo]),
        )

    col_pasos = ft.Column(
        spacing=8,
        controls=[ft.Text("Aún no hay análisis.", color="#E5E7EB", size=13)],
    )
    panel_pasos = seccion_plegable("Procedimiento paso a paso", col_pasos)
        
    largo_text= (
        """>> CURVAE
    - Herramienta de análisis y graficación matemática desarrollada como proyecto académico estudiantil.
        """

        """
>> Equipo de desarrollo: 
    - Alayn Carrillo Hernández
    - Oscar Manuel Reyes Mora
    - David Alejandro Benítez Nuñez 
    """

        """
>> Institución:
    Universidad Tecnológica de La Habana "José Antonio Hecheverría" (CUJAE).
        """
        """
>> 2026 - Desarrollo con fines académicos y educativos. Todos los derechos reservados."""
    )

    contenido_l=ft.Column(
        scroll=ft.ScrollMode.AUTO,
        height=350,
        controls=[
            ft.Text(
                largo_text,
                color="#E5E7EB",
                size=13,
                selectable=True,
            )
        ]
    )
    panel_datos=seccion_plegable("Acerca de", contenido_l)

    fila_historial = ft.Row(wrap=True, spacing=6, run_spacing=6)
    texto_historial_vacio = ft.Text("Aún no hay funciones guardadas.", color="#9CA3AF", size=13)
    btn_borrar_historial = ft.TextButton(
        "Borrar historial",
        style=ft.ButtonStyle(color="#FCA5A5"),
    )
    col_historial = ft.Column(
        spacing=6,
        controls=[texto_historial_vacio, fila_historial, btn_borrar_historial],
    )
    panel_historial = seccion_plegable("Historial", col_historial)

    def refrescar_historial():
        hist = estado["historial"]
        texto_historial_vacio.visible = not hist
        btn_borrar_historial.visible = bool(hist)
        fila_historial.controls = [
            ft.Container(
                bgcolor="#334155",
                border_radius=16,
                padding=ft.Padding.symmetric(vertical=5, horizontal=10),
                on_click=lambda e, ex=ex: cargar_desde_historial(ex),
                content=ft.Text(ex, color="#FFFFFF", size=13),
            )
            for ex in hist
        ]

    def agregar_historial(expr: str):
        expr = expr.strip()
        if not expr:
            return
        hist = [h for h in estado["historial"] if h != expr]
        hist.insert(0, expr)
        estado["historial"] = hist[:MAX_HISTORIAL]
        guardar_historial(estado["historial"])
        refrescar_historial()

    def borrar_historial(e=None):
        estado["historial"] = []
        guardar_historial([])
        refrescar_historial()
        page.update()

    btn_borrar_historial.on_click = borrar_historial

    def cargar_desde_historial(expr: str):
        estado["texto_crudo"] = expr
        estado["cursor"] = len(expr)
        renderizar_visor()
        ejecutar_analisis()

    refrescar_historial()

    # ------------------------------------------------------------------
    # Teclado en pantalla: mostrar / ocultar
    # ------------------------------------------------------------------
    def actualizar_visibilidad_teclado(visible: bool):
        estado["teclado_visible"] = visible
        teclado_panel.visible = visible
        btn_toggle_teclado.icon = (
            ft.Icons.KEYBOARD_ARROW_DOWN if visible else ft.Icons.KEYBOARD
        )
        renderizar_visor()
        page.update()

    def mostrar_teclado(e=None):
        if not estado["teclado_visible"]:
            actualizar_visibilidad_teclado(True)

    def ocultar_teclado(e=None):
        if estado["teclado_visible"]:
            actualizar_visibilidad_teclado(False)

    def alternar_teclado(e=None):
        actualizar_visibilidad_teclado(not estado["teclado_visible"])

    visor.on_click = lambda e: mostrar_teclado()
    btn_toggle_teclado.on_click = alternar_teclado

    # ------------------------------------------------------------------
    # Edición del texto
    # ------------------------------------------------------------------
    def insertar(token: str, retroceso_cursor: int = 0):
        mostrar_teclado()
        txt = estado["texto_crudo"]
        pos = estado["cursor"]
        estado["texto_crudo"] = txt[:pos] + token + txt[pos:]
        estado["cursor"] = pos + len(token) - retroceso_cursor
        renderizar_visor()
        visor.update()

    def mover_cursor(delta: int):
        mostrar_teclado()
        nuevo = estado["cursor"] + delta
        estado["cursor"] = max(0, min(nuevo, len(estado["texto_crudo"])))
        renderizar_visor()
        visor.update()

    def cursor_a(pos: int):
        mostrar_teclado()
        estado["cursor"] = max(0, min(pos, len(estado["texto_crudo"])))
        renderizar_visor()
        visor.update()

    def borrar_uno(e=None):
        mostrar_teclado()
        txt = estado["texto_crudo"]
        pos = estado["cursor"]
        if pos > 0:
            estado["texto_crudo"] = txt[: pos - 1] + txt[pos:]
            estado["cursor"] = pos - 1
            renderizar_visor()
            visor.update()

    def borrar_adelante(e=None):
        mostrar_teclado()
        txt = estado["texto_crudo"]
        pos = estado["cursor"]
        if pos < len(txt):
            estado["texto_crudo"] = txt[:pos] + txt[pos + 1:]
            renderizar_visor()
            visor.update()

    def limpiar_todo(e=None):
        mostrar_teclado()
        estado["texto_crudo"] = ""
        estado["cursor"] = 0
        renderizar_visor()
        visor.update()

    def insertar_ans(e=None):
        ans_val = estado["ans"]
        necesita_parentesis = any(op in ans_val for op in "+-*/^×÷²³ ")
        insertar(f"({ans_val})" if necesita_parentesis else ans_val)

    # ------------------------------------------------------------------
    # Teclado físico
    # ------------------------------------------------------------------
    def manejar_tecla_fisica(e: ft.KeyboardEvent):
        if estado["campo_activo"]:
            return  # se está escribiendo en un campo de rango
        k = e.key
        if k == "Escape":
            ocultar_teclado()
        elif k == "Arrow Left":
            mover_cursor(-1)
        elif k == "Arrow Right":
            mover_cursor(1)
        elif k == "Home":
            cursor_a(0)
        elif k == "End":
            cursor_a(len(estado["texto_crudo"]))
        elif k == "Backspace":
            borrar_uno()
        elif k == "Delete":
            borrar_adelante()
        elif k in ("Enter", "Numpad Enter"):
            ejecutar_analisis()
        elif k in TECLAS_DIRECTAS:
            insertar(TECLAS_DIRECTAS[k])
        elif getattr(e, "ctrl", False) or getattr(e, "meta", False) or getattr(e, "alt", False):
            return
        elif len(k) == 1:
            if getattr(e, "shift", False) and k in SHIFT_US:
                insertar(SHIFT_US[k])
            elif k.isalpha():
                insertar(k.lower())
            elif k in CARACTERES_PERMITIDOS:
                insertar(k)

    page.on_keyboard_event = manejar_tecla_fisica
    page.on_view_pop = lambda e: ocultar_teclado() if estado["teclado_visible"] else None

    # ------------------------------------------------------------------
    # Geometría de la gráfica
    # ------------------------------------------------------------------
    def mitad_vertical() -> float:
        """Mitad de la altura de la ventana para que la escala sea 1:1."""
        w = max(estado["ancho"], 1)
        h = max(estado["alto"], 1)
        return (estado["x_max"] - estado["x_min"]) / 2.0 * h / w

    def calcular_rango_y(puntos, marcas=None):
        """Escala 1:1 (misma unidad en X e Y).

        Sin interacción: centrada en el origen y ampliada solo lo justo para
        que quepan puntos críticos, inflexiones y el corte con el eje Y.
        Con zoom o arrastre: centrada donde el usuario la dejó.
        """
        mitad = mitad_vertical()
        if estado["manual"]:
            c = estado["y_centro"]
            return c - mitad, c + mitad

        marcas = marcas or {}

        lineal = marcas.get("lineal")
        if lineal is not None:
            pm, pb = lineal
            v1 = pm * estado["x_min"] + pb
            v2 = pm * estado["x_max"] + pb
            bajo, alto = min(v1, v2), max(v1, v2)
            c = 0.0
            if alto < -mitad:
                c = alto
            elif bajo > mitad:
                c = bajo
            return c - mitad, c + mitad

        claves = [0.0]
        for _, yc, _t in marcas.get("criticos", []):
            claves.append(yc)
        for _, yi in marcas.get("inflexion", []):
            claves.append(yi)
        # Solo el intercepto exacto con Y: un punto "cercano a x = 0" puede
        # estar pegado a una asíntota (1/x) y estiraba la escala sin motivo.
        y_origen = marcas.get("y_origen")
        if y_origen is not None:
            claves.append(y_origen)
        y_lo = min(-mitad, min(claves))
        y_hi = max(mitad, max(claves))
        if y_hi - y_lo > mitad * 2:
            margen = (y_hi - y_lo) * 0.1
            y_lo, y_hi = y_lo - margen, y_hi + margen
        return y_lo, y_hi

    def a_pantalla(xv: float, yv: float, w: float, h: float):
        y_lo, y_hi = estado["y_min"], estado["y_max"]
        x_min, x_max = estado["x_min"], estado["x_max"]
        ancho_x = (x_max - x_min) or 1e-12
        ancho_y = (y_hi - y_lo) or 1e-12
        px = ((xv - x_min) / ancho_x) * w
        py = h - ((yv - y_lo) / ancho_y) * h
        return px, py

    def dibujar_grafica():
        w = estado["ancho"]
        h = estado["alto"]
        x_min, x_max = estado["x_min"], estado["x_max"]
        y_lo, y_hi = estado["y_min"], estado["y_max"]
        shapes = [cv.Rect(0, 0, w, h, paint=ft.Paint(color="#FFFFFF"))]
        estilo_etiqueta = ft.TextStyle(size=9, color="#6B7280")
        pintura_cuadricula = ft.Paint(color="#E5E7EB", stroke_width=1)

        px0, py0 = a_pantalla(0, 0, w, h)
        # Si un eje queda fuera, las etiquetas se pegan al borde.
        y_etiquetas_x = min(max(py0 + 2, 2), h - 12)
        x_etiquetas_y = min(max(px0 + 3, 2), w - 28)

        paso_x = paso_bonito(x_max - x_min, 12)
        gx = math.ceil(x_min / paso_x) * paso_x
        while gx <= x_max + 1e-9:
            px, _ = a_pantalla(gx, 0, w, h)
            shapes.append(cv.Line(px, 0, px, h, paint=pintura_cuadricula))
            if abs(gx) > paso_x * 1e-6 and 4 < px < w - 10:
                shapes.append(cv.Text(px + 2, y_etiquetas_x, fmt_eje(gx), estilo_etiqueta))
            gx += paso_x

        paso_y = paso_bonito(y_hi - y_lo, 8)
        gy = math.ceil(y_lo / paso_y) * paso_y
        while gy <= y_hi + 1e-9:
            _, py = a_pantalla(0, gy, w, h)
            shapes.append(cv.Line(0, py, w, py, paint=pintura_cuadricula))
            if abs(gy) > paso_y * 1e-6 and 6 < py < h - 6:
                shapes.append(cv.Text(x_etiquetas_y, py - 11, fmt_eje(gy), estilo_etiqueta))
            gy += paso_y

        if 0 <= py0 <= h:
            shapes.append(cv.Line(0, py0, w, py0, paint=ft.Paint(color="#111827", stroke_width=1.8)))
        if 0 <= px0 <= w:
            shapes.append(cv.Line(px0, 0, px0, h, paint=ft.Paint(color="#111827", stroke_width=1.8)))
        if 0 <= px0 <= w and 0 <= py0 <= h:
            shapes.append(cv.Text(px0 + 3, py0 + 2, "0", estilo_etiqueta))

        marcas = estado["marcas"] or {}

        pintura_asintota = ft.Paint(color="#F97316", stroke_width=1.5, stroke_dash_pattern=[6, 4])
        for xv in marcas.get("verticales", []):
            px, _ = a_pantalla(xv, 0, w, h)
            if 0 <= px <= w:
                shapes.append(cv.Line(px, 0, px, h, paint=pintura_asintota))
        pintura_recta = ft.Paint(color="#10B981", stroke_width=1.5, stroke_dash_pattern=[6, 4])
        for m, b, _ in marcas.get("otras", []):
            x1, y1 = a_pantalla(x_min, m * x_min + b, w, h)
            x2, y2 = a_pantalla(x_max, m * x_max + b, w, h)
            shapes.append(cv.Line(x1, y1, x2, y2, paint=pintura_recta))

        pintura_curva = ft.Paint(color="#2563EB", stroke_width=2.5)
        pts = estado["puntos"]
        for i in range(1, len(pts)):
            p1, p2 = pts[i - 1], pts[i]
            if p1 is not None and p2 is not None:
                x1, y1 = a_pantalla(p1[0], p1[1], w, h)
                x2, y2 = a_pantalla(p2[0], p2[1], w, h)
                shapes.append(cv.Line(x1, y1, x2, y2, paint=pintura_curva))

        # Triángulo de pendiente para rectas: avanzar 1 en x y subir m en y
        lineal = marcas.get("lineal")
        if lineal is not None and abs(lineal[0]) > 1e-12:
            pm, pb = lineal
            ax, ay = a_pantalla(0, pb, w, h)
            bx, by = a_pantalla(1, pb, w, h)
            cx, cy = a_pantalla(1, pb + pm, w, h)
            pint_tri = ft.Paint(color="#F59E0B", stroke_width=2)
            shapes.append(cv.Line(ax, ay, bx, by, paint=pint_tri))
            shapes.append(cv.Line(bx, by, cx, cy, paint=pint_tri))
            estilo_tri = ft.TextStyle(size=11, color="#B45309", weight=ft.FontWeight.BOLD)
            shapes.append(cv.Text((ax + bx) / 2 - 3, ay + 3, "1", estilo_tri))
            shapes.append(cv.Text(bx + 4, (by + cy) / 2 - 6, fmt_num(pm), estilo_tri))

        colores_criticos = {"Máx": "#DC2626", "Mín": "#16A34A"}
        for xc, yc, tipo in marcas.get("criticos", []):
            px, py = a_pantalla(xc, yc, w, h)
            if 0 <= px <= w and 0 <= py <= h:
                color = colores_criticos.get(tipo, "#6B7280")
                shapes.append(cv.Circle(px, py, 4.5, paint=ft.Paint(color=color)))
        for xi, yi in marcas.get("inflexion", []):
            px, py = a_pantalla(xi, yi, w, h)
            if 0 <= px <= w and 0 <= py <= h:
                shapes.append(cv.Circle(px, py, 4.5, paint=ft.Paint(color="#9333EA")))

        # Punto tocado por el usuario
        sel = estado["sel"]
        if sel is not None:
            sx, sy = sel
            px, _ = a_pantalla(sx, 0, w, h)
            if sy is None:
                shapes.append(cv.Line(px, 0, px, h, paint=ft.Paint(color="#F59E0B", stroke_width=1.2)))
            else:
                px, py = a_pantalla(sx, sy, w, h)
                shapes.append(cv.Line(px, 0, px, h, paint=ft.Paint(color="#F59E0B", stroke_width=1.0)))
                shapes.append(cv.Circle(px, py, 6.5, paint=ft.Paint(color="#FFFFFF")))
                shapes.append(cv.Circle(px, py, 4.5, paint=ft.Paint(color="#F59E0B")))

        lienzo.width = w
        lienzo.shapes = shapes


    tf_xmin = ft.TextField(
        label="x mín", value="-6", width=92, dense=True, text_size=14,
        bgcolor="#FFFFFF", color="#111827", border_radius=10,
        keyboard_type=ft.KeyboardType.NUMBER,
    )
    tf_xmax = ft.TextField(
        label="x máx", value="6", width=92, dense=True, text_size=14,
        bgcolor="#FFFFFF", color="#111827", border_radius=10,
        keyboard_type=ft.KeyboardType.NUMBER,
    )
    lbl_punto = ft.Text("Toca la curva para ver las coordenadas de un punto.", color="#CBD5E1", size=13)

    def refrescar_campos_rango():
        tf_xmin.value = fmt_num(estado["x_min"])
        tf_xmax.value = fmt_num(estado["x_max"])

    def poner_foco(valor: bool):
        def f(e):
            estado["campo_activo"] = valor
        return f

    for campo in (tf_xmin, tf_xmax):
        campo.on_focus = poner_foco(True)
        campo.on_blur = poner_foco(False)

    def pasar_a_manual():
        if not estado["manual"]:
            estado["y_centro"] = (estado["y_min"] + estado["y_max"]) / 2.0
            estado["manual"] = True

    def redibujar_rapido(completo: bool = False):
        """Redibuja con cálculo numérico; si `completo`, repite el análisis."""
        tr = estado["trazador"]
        if tr is not None:
            try:
                estado["puntos"] = tr(estado["x_min"], estado["x_max"])["puntos"]
            except Exception:
                pass
        estado["y_min"], estado["y_max"] = calcular_rango_y(estado["puntos"], estado["marcas"])
        refrescar_campos_rango()
        dibujar_grafica()
        page.update()
        if completo:
            ejecutar_analisis(ocultar=False)

    def zoom(factor: float, centro_x: float = None):
        pasar_a_manual()
        xr = estado["x_max"] - estado["x_min"]
        nuevo = min(max(xr * factor, ANCHO_MIN), ANCHO_MAX)
        c = (estado["x_min"] + estado["x_max"]) / 2.0 if centro_x is None else centro_x
        t = (c - estado["x_min"]) / xr
        estado["x_min"] = c - t * nuevo
        estado["x_max"] = estado["x_min"] + nuevo
        redibujar_rapido(completo=True)

    def restablecer_vista(e=None):
        estado["x_min"], estado["x_max"] = -6.0, 6.0
        estado["manual"] = False
        estado["y_centro"] = 0.0
        estado["sel"] = None
        lbl_punto.value = "Toca la curva para ver las coordenadas de un punto."
        redibujar_rapido(completo=True)

    def aplicar_rango(e=None):
        try:
            a = float(tf_xmin.value.replace(",", ".").strip())
            b = float(tf_xmax.value.replace(",", ".").strip())
        except Exception:
            lbl_punto.value = "Rango no válido: escribe números."
            lbl_punto.update()
            return
        if not (math.isfinite(a) and math.isfinite(b)) or not (ANCHO_MIN <= b - a <= ANCHO_MAX):
            lbl_punto.value = f"Rango no válido: la ventana debe medir entre {ANCHO_MIN:g} y {ANCHO_MAX:g}."
            lbl_punto.update()
            return
        estado["x_min"], estado["x_max"] = a, b
        estado["manual"] = False
        estado["y_centro"] = 0.0
        estado["sel"] = None
        redibujar_rapido(completo=True)

    tf_xmin.on_submit = aplicar_rango
    tf_xmax.on_submit = aplicar_rango

    def arrastrar(e):
        dx, dy = delta_local(e)
        w, h = max(estado["ancho"], 1), max(estado["alto"], 1)
        pasar_a_manual()
        xr = estado["x_max"] - estado["x_min"]
        yr = 2 * mitad_vertical()
        estado["x_min"] -= dx * xr / w
        estado["x_max"] -= dx * xr / w
        estado["y_centro"] += dy * yr / h
        redibujar_rapido()

    def fin_arrastre(e=None):
        ejecutar_analisis(ocultar=False)

    def rueda(e):
        dy = delta_scroll(e)
        if not dy:
            return
        factor = 1.15 if dy > 0 else 1 / 1.15
        cx = None
        try:
            px, _ = pos_local(e)
            if px:
                xr = estado["x_max"] - estado["x_min"]
                cx = estado["x_min"] + px / max(estado["ancho"], 1) * xr
        except Exception:
            cx = None
        zoom(factor, cx)

    def tocar(e):
        px, _ = pos_local(e)
        w = max(estado["ancho"], 1)
        xv = estado["x_min"] + px / w * (estado["x_max"] - estado["x_min"])
        validos = [p for p in estado["puntos"] if p is not None]
        if validos:
            cercano = min(validos, key=lambda p: abs(p[0] - xv))
            paso = (estado["x_max"] - estado["x_min"]) / 600.0
            if abs(cercano[0] - xv) <= paso * 2:
                estado["sel"] = (cercano[0], cercano[1])
                lbl_punto.value = f"Punto: x = {fmt_num(cercano[0])}, y = {fmt_num(cercano[1])}"
            else:
                estado["sel"] = (xv, None)
                lbl_punto.value = f"x = {fmt_num(xv)}: la función no está definida (o se sale de la gráfica)."
        else:
            estado["sel"] = (xv, None)
            lbl_punto.value = f"x = {fmt_num(xv)}: sin datos."
        dibujar_grafica()
        page.update()

    barra_vista = ft.Row(
        wrap=True,
        spacing=6,
        run_spacing=6,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            tf_xmin,
            tf_xmax,
            ft.IconButton(ft.Icons.CHECK, icon_color="#FFFFFF", bgcolor="#7C3AED",
                          tooltip="Aplicar rango", on_click=aplicar_rango),
            ft.IconButton(ft.Icons.ZOOM_IN, icon_color="#FFFFFF", bgcolor="#25374D",
                          tooltip="Acercar", on_click=lambda e: zoom(1 / 1.5)),
            ft.IconButton(ft.Icons.ZOOM_OUT, icon_color="#FFFFFF", bgcolor="#25374D",
                          tooltip="Alejar", on_click=lambda e: zoom(1.5)),
            ft.IconButton(ft.Icons.RESTART_ALT, icon_color="#FFFFFF", bgcolor="#25374D",
                          tooltip="Restablecer vista", on_click=restablecer_vista),
        ],
    )

    def mostrar_pasos(pasos):
        controles = []
        for titulo, texto in pasos:
            controles.append(ft.Text(titulo, color="#FFFFFF", size=13, weight=ft.FontWeight.BOLD))
            controles.append(ft.Text(texto, color="#E5E7EB", size=13, selectable=True))
        col_pasos.controls = controles or [ft.Text("Sin datos.", color="#E5E7EB", size=13)]

    def aplicar_resultado(expr_actual, res, err, ventana):
        reintentar = False
        try:
            if err is None:
                if expr_actual != estado.get("expr_vista"):
                    estado["expr_vista"] = expr_actual
                    estado["manual"] = False
                    estado["y_centro"] = 0.0
                    estado["sel"] = None
                    lbl_punto.value = "Toca la curva para ver las coordenadas de un punto."
                estado["puntos"] = res["puntos"]
                estado["marcas"] = res.get("marcas", {})
                try:
                    estado["trazador"] = crear_trazador(expr_actual)
                except Exception:
                    estado["trazador"] = None
                if expr_actual:
                    estado["ans"] = expr_actual
                    agregar_historial(expr_actual)
                v_dom.value = res["dominio"]
                v_sim.value = res["simetria"]
                v_int.value = res["interceptos"]
                v_mon.value = res["monotonia"]
                v_con.value = res["concavidad"]
                v_cri.value = res["criticos"]
                v_inf.value = res["inflexion"]
                v_asi.value = res["asintotas"]
                mostrar_pasos(res.get("pasos", []))
            else:
                estado["puntos"] = []
                estado["marcas"] = {}
                estado["trazador"] = None
                for v in valores_tarjetas:
                    v.value = "—"
                v_dom.value = f"Revisa la expresión: {err}"
                col_pasos.controls = [ft.Text("No hay análisis: revisa la expresión.", color="#E5E7EB", size=13)]
            # Si la ventana cambió mientras se calculaba, se repite
            reintentar = estado["pendiente"] or ventana != (estado["x_min"], estado["x_max"])
            estado["y_min"], estado["y_max"] = calcular_rango_y(estado["puntos"], estado["marcas"])
            dibujar_grafica()
        finally:
            indicador.visible = False
            estado["ocupado"] = False
            estado["pendiente"] = False
            page.update()
        if reintentar:
            ejecutar_analisis(ocultar=False)

    def ejecutar_analisis(e=None, ocultar: bool = True):
        if estado["ocupado"]:
            estado["pendiente"] = True
            return
        estado["ocupado"] = True
        expr_actual = estado["texto_crudo"].strip()
        ventana = (estado["x_min"], estado["x_max"])
        indicador.visible = True
        if ocultar:
            ocultar_teclado()
        page.update()

        def trabajo():
            res, err = None, None
            try:
                res = analizar_curva(expr_actual, ventana[0], ventana[1])
            except Exception as ex:
                err = ex
            aplicar_resultado(expr_actual, res, err, ventana)

        if hasattr(page, "run_thread"):
            page.run_thread(trabajo)
        else:
            threading.Thread(target=trabajo, daemon=True).start()

    # ------------------------------------------------------------------
    # Teclado en pantalla
    # ------------------------------------------------------------------
    def tecla(
        etiqueta: str,
        valor: str = None,
        bg: str = "#334155",
        fg: str = "#FFFFFF",
        on_click=None,
        retroceso: int = 0,
    ):
        tok = etiqueta if valor is None else valor
        return ft.Button(
            etiqueta,
            expand=True,
            style=ft.ButtonStyle(
                bgcolor=bg,
                color=fg,
                shape=ft.RoundedRectangleBorder(radius=8),
                padding=ft.Padding.symmetric(vertical=9, horizontal=2),
            ),
            on_click=on_click or (lambda e, t=tok, r=retroceso: insertar(t, r)),
        )

    grid_123 = ft.Column(
        spacing=5,
        visible=True,
        controls=[
            ft.Row([
                tecla("x", bg="#1E293B"),
                tecla("π", bg="#1E293B"),
                tecla("e", bg="#1E293B"),
                tecla("7"),
                tecla("8"),
                tecla("9"),
                tecla("×", bg="#475569"),
                tecla("÷", bg="#475569"),
            ]),
            ft.Row([
                tecla("x²", "²", bg="#1E293B"),
                tecla("xⁿ", "^", bg="#1E293B"),
                tecla("√", "√(", bg="#1E293B"),
                tecla("4"),
                tecla("5"),
                tecla("6"),
                tecla("+", bg="#475569"),
                tecla("-", bg="#475569"),
            ]),
            ft.Row([
                tecla("|x|", "abs(", bg="#1E293B"),
                tecla("(", bg="#1E293B"),
                tecla(")", bg="#1E293B"),
                tecla("1"),
                tecla("2"),
                tecla("3"),
                tecla("CLR", bg="#64748B", on_click=limpiar_todo),
                tecla("⌫", bg="#DC2626", on_click=borrar_uno),
            ]),
            ft.Row([
                tecla("ans", bg="#475569", on_click=insertar_ans),
                tecla("0"),
                tecla("."),
                tecla("<", bg="#475569", on_click=lambda e: mover_cursor(-1)),
                tecla(">", bg="#475569", on_click=lambda e: mover_cursor(1)),
                tecla("↵", bg="#D97706", on_click=ejecutar_analisis),
            ]),
        ],
    )

    grid_fx = ft.Column(
        spacing=5,
        visible=False,
        controls=[
            ft.Row([
                tecla("sen", "sen("),
                tecla("cos", "cos("),
                tecla("tg", "tan("),
            ]),
            ft.Row([
                tecla("sen⁻¹", "arcsen("),
                tecla("cos⁻¹", "arccos("),
                tecla("tg⁻¹", "arctan("),
            ]),
            ft.Row([
                tecla("ln", "ln("),
                tecla("log₁₀", "log10("),
                tecla("logₐ", "(ln()/ln())", retroceso=7),
            ]),
            ft.Row([
                tecla("eˣ", "e^("),
                tecla("10ˣ", "10^("),
                tecla("ⁿ√", "()^(1/)", retroceso=6),
            ]),
            ft.Row([
                tecla("(", bg="#1E293B"),
                tecla(")", bg="#1E293B"),
                tecla("<", bg="#475569", on_click=lambda e: mover_cursor(-1)),
                tecla(">", bg="#475569", on_click=lambda e: mover_cursor(1)),
                tecla("⌫", bg="#DC2626", on_click=borrar_uno),
                tecla("↵", bg="#D97706", on_click=ejecutar_analisis),
            ]),
        ],
    )

    def estilo_pestana(activa: bool):
        return ft.ButtonStyle(
            bgcolor="#7C3AED" if activa else "#25374D",
            color="#FFFFFF",
            shape=ft.RoundedRectangleBorder(radius=16),
            padding=ft.Padding.symmetric(vertical=6, horizontal=14),
        )

    def cambiar_pestana(nombre: str):
        estado["pestana"] = nombre
        grid_123.visible = nombre == "123"
        grid_fx.visible = nombre == "f(x)"
        btn_tab_123.style = estilo_pestana(nombre == "123")
        btn_tab_fx.style = estilo_pestana(nombre == "f(x)")
        teclado_panel.update()

    btn_tab_123 = ft.Button(
        "123",
        style=estilo_pestana(True),
        on_click=lambda e: cambiar_pestana("123"),
    )

    btn_tab_fx = ft.Button(
        "f(x)",
        style=estilo_pestana(False),
        on_click=lambda e: cambiar_pestana("f(x)"),
    )

    teclado_panel.content = ft.Column(
        spacing=6,
        controls=[
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Row(spacing=6, controls=[btn_tab_123, btn_tab_fx]),
                    ft.IconButton(
                        icon=ft.Icons.KEYBOARD_ARROW_DOWN,
                        icon_color="#CBD5E1",
                        tooltip="Ocultar teclado",
                        on_click=ocultar_teclado,
                    ),
                ],
            ),
            grid_123,
            grid_fx,
        ],
    )

    caja_lienzo = ft.Container(
        border_radius=12,
        clip_behavior=ft.ClipBehavior.HARD_EDGE,
        height=alto_lienzo,
        content=ft.Row([lienzo], spacing=0),
    )

    zona_grafica = ft.GestureDetector(
        drag_interval=30,
        on_tap_down=tocar,
        on_pan_update=arrastrar,
        on_pan_end=fin_arrastre,
        on_scroll=rueda,
        content=caja_lienzo,
    )

    zona_superior = ft.Column(
        expand=True,
        scroll=ft.ScrollMode.AUTO,
        spacing=10,
        horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        controls=[
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Text("Trazador de Curvas", color="#FFFFFF", size=20, weight=ft.FontWeight.BOLD),
                    indicador,
                ],
            ),
            zona_grafica,
            lbl_punto,
            barra_vista,
            ft.Text("Propiedades de la Curva", color="#FFFFFF", size=17, weight=ft.FontWeight.BOLD),
            ft.Row([t_dom, t_sim]),
            ft.Row([t_int, t_mon]),
            ft.Row([t_con, t_cri]),
            ft.Row([t_inf, t_asi]),
            panel_pasos,
            panel_historial,
            panel_datos,
        ],
    )

    barra_inferior = ft.Column(
        spacing=6,
        controls=[
            ft.Row([visor, btn_toggle_teclado], vertical_alignment=ft.CrossAxisAlignment.CENTER),
            teclado_panel,
        ],
    )

    page.add(
        ft.Column(
            expand=True,
            spacing=8,
            controls=[
                zona_superior,
                barra_inferior,
            ],
        )
    )

    dibujar_grafica()
    page.update()
    ejecutar_analisis()


if __name__ == "__main__":
    ft.run(main)

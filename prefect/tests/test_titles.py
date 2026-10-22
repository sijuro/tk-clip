"""Tests de la composición determinista del título de TikTok."""

from flows.titles import compose_title, title_for_cut


def test_titulo_por_defecto_usa_sign_mas_sufijo():
    assert compose_title("Hola", "@cuenta", "#tag") == "Hola @cuenta #tag"


def test_title_de_deepseek_sustituye_al_sign():
    cut = {"sign": "Cartel", "title": "Título del modelo"}
    assert (
        title_for_cut(cut, "@cuenta", "#tag", "usa títulos directos")
        == "Título del modelo @cuenta #tag"
    )


def test_title_de_deepseek_se_ignora_sin_reglas_adicionales():
    cut = {"sign": "Cartel", "title": "Título del modelo"}
    assert title_for_cut(cut, "@cuenta", "#tag") == "Cartel @cuenta #tag"


def test_no_duplica_menciones_ni_hashtags():
    assert (
        compose_title("Hola @cuenta", "@cuenta", "#tag")
        == "Hola @cuenta #tag"
    )
    assert (
        compose_title("Hola", "@cuenta @cuenta", "#tag #tag")
        == "Hola @cuenta #tag"
    )


def test_sin_sufijo_devuelve_el_cuerpo():
    assert compose_title("Hola", "", "") == "Hola"


def test_normaliza_saltos_de_linea_y_espacios():
    assert compose_title("Hola\n\nmundo", " @cuenta ", " #tag ") == (
        "Hola mundo @cuenta #tag"
    )


def test_recorta_el_cuerpo_antes_que_el_sufijo():
    title = compose_title("x" * 3000, "@cuenta", "#tag")
    assert len(title) <= 2200
    assert title.endswith("@cuenta #tag")

import plotly.graph_objects as go
from charts import CATEGORY_COLORS, DELAY_SCALE, GAIN_SCALE, base_layout, empty_figure
from loader import CATEGORIES


def test_palette():
    assert set(CATEGORY_COLORS) == set(CATEGORIES) and len(DELAY_SCALE) == 5 and len(GAIN_SCALE) == 5


def test_layout_helpers():
    assert "Keine Daten" in empty_figure().layout.annotations[0].text
    assert "Archivo" in base_layout(go.Figure()).layout.font.family

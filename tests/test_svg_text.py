import re

from ensheet.pipeline import MUSIC_TEXT_PATTERN, _draw_music_text, _flatten_text

# Verovio 6.4.1 page-2 header, trimmed
HEADER = (
    '<text font-size="0px"> <tspan class="rend" x="10000" y="219" text-anchor="middle">'
    '<tspan class="text"><tspan font-size="324px">– </tspan></tspan>'
    '<tspan class="num"><title class="labelAttr">page</title>'
    '<tspan class="text"><tspan font-size="324px">2</tspan></tspan></tspan>'
    '<tspan class="text"><tspan font-size="324px"> –</tspan></tspan></tspan></text>'
)


def test_flatten_text_merges_header_into_one_positioned_string():
    flattened = re.sub(r"<text [^>]*>\s*<tspan [^>]*\bx=.*?</text>", _flatten_text, HEADER, flags=re.S)
    assert flattened == '<text x="10000" y="219" text-anchor="middle" font-size="324px">– 2 –</text>'


# Verovio 6.4.1 tempo mark "♩ = 158", trimmed: the note is a Leipzig (SMuFL) glyph, U+E1D5
TEMPO = (
    '<text x="801" y="1211" font-size="0px"><tspan class="rend"><tspan class="text">'
    '<tspan font-family="Leipzig" font-size="720px"></tspan></tspan></tspan>'
    '<tspan class="text"><tspan font-size="405px"> = </tspan></tspan>'
    '<tspan class="text"><tspan font-size="405px">158</tspan></tspan></text>'
)


def test_draw_music_text_outlines_glyph_and_lays_out_words():
    drawn = re.sub(MUSIC_TEXT_PATTERN, _draw_music_text, TEMPO, flags=re.S)
    assert "Leipzig" not in drawn and "" not in drawn  # no glyph left for svglib to draw as a box
    assert '<g transform="translate(801.0,1211.0) scale(0.72)"><g id="E1D5"><path' in drawn
    words = re.findall(r'<text x="([\d.]+)"[^>]*>([^<]*)</text>', drawn)
    assert [text for _, text in words] == ["=", "158"]
    assert 801 + 302 * 0.72 < float(words[0][0]) < float(words[1][0])  # after the glyph's advance, left to right

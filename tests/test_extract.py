from puolueohjelmat import extract_html, extract_pdf

BODY = "Tämä on leipätekstiä, joka jatkuu pitkään ja kertoo ohjelman sisällöstä. " * 4


def _page(n: int, texts: list[tuple[int, int, str]]) -> str:
    rows = "\n".join(
        f'<text top="{top}" left="100" width="500" height="20" font="{font}">{t}</text>'
        for top, font, t in texts
    )
    return (
        f'<page number="{n}" position="absolute" top="0" left="0" height="1200" width="800">\n'
        '<fontspec id="0" size="12" family="Body" color="#000"/>\n'
        '<fontspec id="1" size="24" family="Head" color="#000"/>\n'
        f"{rows}\n</page>"
    )


def _xml(pages: list[str], outline: str = "") -> str:
    return '<?xml version="1.0"?>\n<pdf2xml>\n' + "\n".join(pages) + outline + "\n</pdf2xml>"


def test_fontsize_split_and_running_header():
    pages = [
        _page(1, [(50, 0, "OHJELMA 2027"), (100, 1, "1. Ilmasto"), (130, 0, BODY), (1150, 0, "1")]),
        _page(2, [(50, 0, "OHJELMA 2027"), (100, 0, BODY), (1150, 0, "2")]),
        _page(3, [(50, 0, "OHJELMA 2027"), (100, 1, "2. Koulutus"), (130, 0, BODY), (1150, 0, "3")]),
    ]
    ex = extract_pdf.extract_xml(_xml(pages))
    assert ex.split_method == "fontsize"
    assert [s.heading for s in ex.sections] == ["1. Ilmasto", "2. Koulutus"]
    assert ex.sections[0].page_start == 1 and ex.sections[0].page_end == 2
    assert "OHJELMA 2027" not in ex.sections[0].text  # running header dropped
    assert ex.sections[1].page_start == 3


def test_outline_split_uses_page_spelling():
    pages = [
        _page(1, [(100, 0, BODY)]),
        _page(2, [(100, 1, "Luonto ja"), (125, 1, "metsät"), (160, 0, BODY)]),
        _page(3, [(100, 1, "Talous"), (160, 0, BODY)]),
        _page(4, [(100, 0, BODY)]),
    ]
    outline = (
        '<outline><item page="1">Alku</item><item page="2">Luonto jametsät</item>'
        '<item page="3">Talous</item></outline>'
    )
    ex = extract_pdf.extract_xml(_xml(pages, outline))
    assert ex.split_method == "outline"
    heads = [s.heading for s in ex.sections]
    assert "Luonto ja metsät" in heads  # the page's spacing, not the bookmark's
    talous = next(s for s in ex.sections if s.heading == "Talous")
    assert (talous.page_start, talous.page_end) == (3, 4)
    assert not talous.text.startswith("Talous")


def test_pages_fallback_when_no_headings():
    pages = [_page(i, [(100, 0, BODY)]) for i in range(1, 4)]
    ex = extract_pdf.extract_xml(_xml(pages))
    assert ex.split_method == "pages"
    assert [s.page_start for s in ex.sections] == [1, 2, 3]


POHTIVA = f"""<html><head><title>Pohtiva - X</title></head><body>
<nav><a href="/">Etusivu</a></nav>
<main><h1>Puolue</h1><ul class="no-bullet"><li>Vuosi: 2025</li></ul>
<div class="platform">
<h1>OHJELMA</h1><p>Johdantoteksti.</p>
<h2>1 Luonto</h2><p>{BODY}</p>
<h3>Metsät</h3><p>{BODY}</p><div class="share-buttons">Jaa Facebookissa</div>
<h2>2 Talous</h2><p>{BODY}</p>
</div></main><footer>Yhteystiedot</footer></body></html>"""


def test_html_root_and_headings():
    ex = extract_html.extract(POHTIVA)
    assert ex.split_method == "html-headings"
    heads = [(s.level, s.heading) for s in ex.sections]
    assert heads == [(2, "1 Luonto"), (3, "Metsät"), (2, "2 Talous")]
    metsat = ex.sections[1]
    assert metsat.path == ["OHJELMA", "1 Luonto"]
    assert "Facebookissa" not in metsat.text
    assert all("Yhteystiedot" not in s.text and "Etusivu" not in s.text for s in ex.sections)
    assert ex.sections[0].page_start is None  # HTML has no pages
    assert "Johdantoteksti" in ex.sections[0].text  # short lead folded forward, not lost


def test_html_picks_fullest_article():
    teaser = "<article><h2>Uutinen</h2><p>Lyhyt.</p></article>"
    page = f"<html><body>{teaser}<article><h2>Ohjelma</h2><p>{BODY * 6}</p></article>{teaser}</body></html>"
    ex = extract_html.extract(page)
    assert [s.heading for s in ex.sections] == ["Ohjelma"]

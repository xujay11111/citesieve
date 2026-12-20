"""Regression for unnumbered author–date PDF bibliographies with wrapped page numbers."""

from citesieve.project.intake import literal_fields, split_references


def test_unnumbered_page_range_continuations_are_not_reference_numbers():
    references = [
        "Antonopoulos, Andreas M. (2017): Mastering Bitcoin, 2. Ed., O’Reilly, p. 1-14,\n213-268.",
        "Ardia, David, Keven Bluteau and Maxime Rüede (2019): “Regime changes in Bitcoin GARCH volatility dynamics”, in: Finance Research Letters, p. 266-271.",
        "Caporale, Guglielmo Maria and Timur Zekokh (2018): “Persistence in the cryptocurrency market”, p. 141-\n148. ",
        "Fleming, Jeff and Chris Kirby (2003): “A Closer Look at the Relation between GARCH and Stochastic Autoregressive Volatility”, p. 365-\n419. ",
        "Forney, G. David (1973): “The Viterbi Algorithm”, in: Proceedings of the IEEE.",
    ]
    blocks = split_references("\n \n".join(references))
    assert blocks == [ref.strip() for ref in references]
    entries = [literal_fields(block, i + 1) for i, block in enumerate(blocks)]
    assert entries[0]["title"] == "Mastering Bitcoin"
    assert entries[0]["author"] == "Andreas M. Antonopoulos"
    assert entries[1]["author"] == "David Ardia and Keven Bluteau and Maxime Rüede"
    assert entries[1]["title"] == "Regime changes in Bitcoin GARCH volatility dynamics"
    assert [entry["year"] for entry in entries] == ["2017", "2019", "2018", "2003", "1973"]
    assert all(entry["_extraction_review"] for entry in entries)
    assert entries[3]["_raw_reference"] == references[3].strip()


def test_numbered_bibliography_preserves_wrapped_page_range():
    text = "1. First cited paper, p. 141-\n148. \n2. Second cited paper."
    assert split_references(text) == [
        "1. First cited paper, p. 141-\n148.",
        "2. Second cited paper.",
    ]


def test_chicago_author_date_without_blank_lines():
    refs = [
        'Ante, Lennart. 2023. “How Elon Musk’s Twitter Activity Moves Cryptocurrency Markets.” Technological\nForecasting and Social Change 186 (January): 122112.',
        'Stock, James H., and Mark W. Watson. 2001. “Vector Autoregressions.” Journal of Economics 15 (4): 101–15.',
        'Dwivedi, Yogesh K., Elvira Ismagilova, and Jenna\nJacobson. 2021. “Setting the Future of Digital Media.” Journal of Information Management 59: 102168.',
        '“Implications of ‘Short Squeezes’ on Financial Market Efficiency.” n.d. Accessed April 16, 2023.\nhttps://www.example.org/16321.',
        'Saif, Hassan, Yulan He, and Harith Alani. n.d. “Alleviating Data Sparsity.” Accessed April 16, 2023.',
    ]
    blocks = split_references("\n".join(refs))
    assert blocks == refs
    entries = [literal_fields(block, i + 1) for i, block in enumerate(blocks)]
    assert entries[1]["author"] == "James H. Stock and Mark W. Watson"
    assert entries[1]["title"] == "Vector Autoregressions"
    assert entries[2]["author"] == "Yogesh K. Dwivedi and Elvira Ismagilova and Jenna Jacobson"
    assert [entry.get("year") for entry in entries] == ["2023", "2001", "2021", None, None]
    assert [entry["_raw_reference"] for entry in entries] == refs


def test_institution_before_numbered_series_and_embedded_quotations():

    entry = literal_fields("Smith, Jane (2020): An analysis of prices, Economic Risk Berlin, "
                           "SFB 649 Discussion Paper No. 2020-031, available online.", 1)
    assert entry["title"] == "An analysis of prices"
    entry = literal_fields("Smith, Jane (2020): A study, Economic Risk Berlin, and more.", 1)
    assert "Economic Risk Berlin" in entry["title"]
    entry = literal_fields("Smith, Jane (2020): “A study of “words” in\ncontext”, in: Words.", 2)
    assert entry["title"] == "A study of “words” in context"

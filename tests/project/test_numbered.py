"""Strict parsing of numbered biomedical journal and book references."""

from citesieve.project.numbered import parse_numbered_biomed


def test_numbered_article_preserves_multiline_authors_and_title_colons():
    assert parse_numbered_biomed(
        "9. Brachat S, Dietrich FS, Voegeli S, Zhang Z, Stuart L, Lerch A, Gates K, Gaffney\n"
        "T, Philippsen P: Reinvestigation of the Saccharomyces cerevisiae genome\n"
        "annotation by comparison to the genome of a related fungus: Ashbya\n"
        "gossypii. Genome Biol 2003, 4(7):R45."
    ) == {
        "author": "Brachat, S. and Dietrich, F. S. and Voegeli, S. and Zhang, Z. and Stuart, L. and Lerch, A. and Gates, K. and Gaffney, T. and Philippsen, P.",
        "title": "Reinvestigation of the Saccharomyces cerevisiae genome annotation by comparison to the genome of a related fungus: Ashbya gossypii",
        "ENTRYTYPE": "article", "journal": "Genome Biol", "year": "2003", "volume": "4", "number": "7", "pages": "R45",
    }


def test_numbered_article_preserves_truncation_compound_surnames_and_dotted_journal():
    result = parse_numbered_biomed(
        "4. Le Roch KG, De La Vega P, Carucci DJ et al: Discovery of gene function in S. cerevisiae. "
        "J. Biol. Chem. 2003, 301(5639):1503-\n1508."
    )
    assert result == {
        "author": "Le Roch, K. G. and De La Vega, P. and Carucci, D. J. and others",
        "title": "Discovery of gene function in S. cerevisiae", "ENTRYTYPE": "article",
        "journal": "J. Biol. Chem.", "year": "2003", "volume": "301", "number": "5639", "pages": "1503-1508",
    }


def test_numbered_book_and_title_question_mark():
    assert parse_numbered_biomed(
        "19. Press WH, Vetterling WT, Teukolsky SA, Flannery BP: Numerical recipes in C. "
        "New York: Cambridge University Press; 1992."
    ) == {
        "author": "Press, W. H. and Vetterling, W. T. and Teukolsky, S. A. and Flannery, B. P.",
        "title": "Numerical recipes in C", "ENTRYTYPE": "book", "address": "New York",
        "publisher": "Cambridge University Press", "year": "1992",
    }
    assert parse_numbered_biomed(
        "14. Vanhee-Brossollet C, Vaquero C: Do natural antisense transcripts make sense in eukaryotes? Gene 1998, 211(1):1-9."
    )["title"].endswith("eukaryotes?")
    assert parse_numbered_biomed(
        "39. Feller W: An Introduction to Probability Theory and Its Applications. In., vol. 1. New York: Wiley; 1968: 41-45."
    )["pages"] == "41-45"


def test_numbered_parser_rejects_incomplete_or_compound_citations():
    assert parse_numbered_biomed("10. Saccharomyces Genome Database [ftp://ftp.yeastgenome.org/yeast/]") is None
    assert parse_numbered_biomed("1. Smith J: A title with no source") is None
    assert parse_numbered_biomed("Smith Jane: A title. Science 2001, 3:1-4.") is None
    assert parse_numbered_biomed("1. Smith J: One article. Science 2001, 3:1-4.\n2. Doe A: Another. Nature 2002, 4:1-5.") is None
    assert parse_numbered_biomed("1. Smith J: One article. Science 2001, 3:1-4. 2. Doe A: Another. Nature 2002, 4:1-5.") is None
    assert parse_numbered_biomed("1. Smith J: One book. New York: Wiley; 1968. 2. Doe A: Another. Boston: Wiley; 2002.") is None


def test_numbered_page_continuation_is_not_a_second_reference():
    result = parse_numbered_biomed(
        "27. Bernstein BE, Tong JK, Schreiber SL: Genomewide studies of histone\n"
        "deacetylase function in yeast. Proc Natl Acad Sci U S A 2000, 97(25):13708-\n13713."
    )
    assert result["pages"] == "13708-13713"
    assert result["journal"] == "Proc Natl Acad Sci U S A"


def test_vancouver_icmje_article_parsing_and_rejection():
    res = parse_numbered_biomed(
        "1. Smith AB, Jones CD. Structural dynamics of folding proteins. Nature. 2020;580(7801):123-130."
    )
    assert res == {
        "author": "Smith, A. B. and Jones, C. D.",
        "ENTRYTYPE": "article",
        "title": "Structural dynamics of folding proteins",
        "journal": "Nature",
        "year": "2020",
        "volume": "580",
        "number": "7801",
        "pages": "123-130",
    }

    with_etal_doi = parse_numbered_biomed(
        "12. Jumper J, Evans R, Pritzel A, et al. Highly accurate protein structure prediction with AlphaFold. "
        "Nature. 2021 Jul;596(7873):583-589. doi:10.1038/s41586-021-03819-2."
    )
    assert with_etal_doi == {
        "author": "Jumper, J. and Evans, R. and Pritzel, A. and others",
        "ENTRYTYPE": "article",
        "title": "Highly accurate protein structure prediction with AlphaFold",
        "journal": "Nature",
        "year": "2021",
        "volume": "596",
        "number": "7873",
        "pages": "583-589",
        "doi": "10.1038/s41586-021-03819-2",
    }

    # Dotted journal abbreviation keeps dots; compound Vancouver citations are rejected
    dotted = parse_numbered_biomed(
        "3. Doe J. Discovery in yeast. J. Biol. Chem. 2019;294:100-108."
    )
    assert dotted is not None
    assert dotted["journal"] == "J. Biol. Chem."
    assert dotted["volume"] == "294"
    assert (
        parse_numbered_biomed(
            "1. Smith AB. First paper. Nature. 2020;580:1-5. 2. Jones CD. Second paper. Science. 2021;371:10-15."
        )
        is None
    )

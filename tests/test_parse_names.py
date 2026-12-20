from racepred.parse.names import normalise_name


def test_names():
    assert normalise_name("Frankel (GB)") == "frankel"
    assert normalise_name("Dawn's Early Light (IRE)") == "dawns early light"
    assert normalise_name("  Mr.  Big-Shot ") == "mr big shot"
    assert normalise_name(None) == ""

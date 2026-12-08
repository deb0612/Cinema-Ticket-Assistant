from windows.cinemas.vieshow_adapter import (
    VieshowAdapter,
    ADAPTER_VERSION
)


def main():

    cases = [
        ("01 Original sold status",
         "Sold", "1", "sold.png", "",
         "OCCUPIED", "STANDARD"),

        ("02 New sold status",
         "Sold", "3", "sold.png", "",
         "RESERVED", "STANDARD"),

        ("03 Reject contradictory type",
         "Empty", "3", "sold.png", "",
         "UNKNOWN", "UNKNOWN"),

        ("04 Reject contradictory image",
         "Sold", "3", "standard_available.png", "",
         "UNKNOWN", "UNKNOWN"),

        ("05 Reject missing image",
         "Sold", "3", "", "",
         "UNKNOWN", "UNKNOWN"),

        ("06 Respect unselectable class",
         "Sold", "3", "sold.png", "unselectable",
         "DISABLED", "UNKNOWN"),

        ("07 Preserve available status",
         "Empty", "0", "standard_available.png", "",
         "AVAILABLE", "STANDARD"),

        ("08 Preserve selected status",
         "Empty", "5", "standard_selected.png", "",
         "SELECTED", "STANDARD")
    ]

    print("=" * 55)
    print("Vieshow Adapter Status 3 Regression Test")
    print("Adapter version:", ADAPTER_VERSION)
    print("=" * 55)

    for case in cases:

        name, dtype, raw, img, css, es, et = case

        status, seat_type = VieshowAdapter.classify_seat(
            dtype, raw, img, css
        )

        assert status.value == es, name
        assert seat_type.value == et, name

        print("[PASS]", name)

    print("=" * 55)
    print("ALL 8 TESTS PASSED")
    print("=" * 55)


if __name__ == "__main__":
    main()


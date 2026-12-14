"""Aircraft rules shared by the dispatch engine and the flight server.

Single Python source for the list of widebody ICAO types that get the longer
turnaround. web/app.js keeps its own copy for the window
(DISPATCH_WIDEBODY_TURNAROUND_ICAOS); tests/test_shared_rules_parity.py fails if
the two lists drift apart.
"""

WIDEBODY_TURNAROUND_ICAOS = frozenset({
    "A306", "A310", "A332", "A333", "A338", "A339", "A342", "A343", "A345", "A346",
    "A359", "A35K", "A388",
    "B742", "B744", "B748", "B74S", "B762", "B763", "B764",
    "B772", "B77L", "B77W", "B788", "B789", "B78X",
    "DC10", "IL96", "L101", "MD11",
})

WIDEBODY_FAMILY_GROUPS = frozenset({
    "A300_FAM", "A330_FAM", "A350_FAM", "A380_FAM",
    "B747_FAM", "B767_FAM", "B777_FAM", "B787_FAM", "MD11_FAM",
})

WIDEBODY_NAME_TOKENS = ("A330", "A340", "A350", "A380", "747", "767", "777", "787", "MD-11", "MD11")

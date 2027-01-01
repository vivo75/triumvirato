import unittest

from triumvirato.voting import parse, prompt_for, tally


def ballots(table, wrong=()):
    """table: {giudice: {candidato: punteggio}}; wrong: coppie (giudice, candidato)."""
    return {(j, c): {"score": s, "correct": (j, c) not in wrong}
            for j, row in table.items() for c, s in row.items()}


class ParseTest(unittest.TestCase):
    def test_code_ballot(self):
        text = ("analisi...\nREADABILITY: 2 commenti ridondanti\n**CORRECT:** yes\n"
                "CONCISENESS: 20\nREADABILITY: 1\nCONSISTENCY: **15**\nPRACTICES: 6/20")
        ballot = parse("code", text)
        self.assertTrue(ballot["correct"])
        self.assertFalse(ballot["uniform"])
        self.assertAlmostEqual(ballot["score"], (19 + 0 + 14 + 5) / 19 / 4)

    def test_incomplete_fractional_or_out_of_range(self):
        self.assertIsNone(parse("text", "CORRECT: no\nCLARITY: 14"))
        for bad in ("15.5", "21", "100", "0"):
            self.assertIsNone(parse("text", f"CORRECT: yes\nCOMPLETENESS: {bad}\nCLARITY: 14"))

    def test_scale(self):
        text = "CORRECT: yes\nCOMPLETENESS: 100\nCLARITY: 100"
        self.assertEqual(parse("text", text, 100)["score"], 1)
        self.assertIn("- 18-20:", prompt_for("text", "r", "a"))
        self.assertIn("- 90-100:", prompt_for("text", "r", "a", 100))

    def test_translated_labels(self):
        text = "CORRECT: yes\nCONCISENZA: 19\nLEGGIBILITÀ: 18\nCOERENZA: 17\nPRATICHE: 16"
        self.assertEqual(list(parse("code", text)["marks"].values()), [19, 18, 17, 16])

    def test_echoed_template_is_not_a_ballot(self):
        self.assertIsNone(parse("code", prompt_for("code", "r", "a")))


class TallyTest(unittest.TestCase):
    def test_strict_judge_does_not_help_itself(self):
        # C è severo con tutti, ma conta solo la differenza.
        result = tally("ABC", ballots({
            "A": {"A": .8, "B": .9, "C": .7},
            "B": {"A": .8, "B": .9, "C": .7},
            "C": {"A": .1, "B": .2, "C": .3}}))
        self.assertEqual(result["winner"], "B")

    def test_self_vote_alone_does_not_decide(self):
        result = tally("ABC", ballots({
            "A": {"A": 1.0, "B": 0.0, "C": 0.0},
            "B": {"A": .5, "B": .75, "C": .5},
            "C": {"A": .5, "B": .75, "C": .5}}))
        self.assertEqual(result["winner"], "B")

    def test_cycle_drops_smallest_margin(self):
        # Un giudice per duello: A>B di .5, B>C di .25, C>A di .125.
        table = ballots({"x": {"A": .75, "B": .25}, "y": {"B": .5, "C": .25},
                         "z": {"C": .5, "A": .375}})
        result = tally("ABC", table)
        self.assertEqual(result["winner"], "A")
        self.assertEqual(result["discarded"], [("C", "A")])

    def test_small_margin_is_a_tie(self):
        table = ballots({j: {"A": .80, "B": .85} for j in "xyz"})
        self.assertEqual(tally("AB", table)["winner"], "B")
        self.assertEqual(tally("AB", table, tie=.1)["winner"], "A")

    def test_wrong_answers(self):
        table = {j: {"A": 1.0, "B": .5} for j in "xyz"}
        one = tally("AB", ballots(table, wrong=[("x", "A")]))
        two = tally("AB", ballots(table, wrong=[("x", "A"), ("y", "A")]))
        every = tally("AB", ballots(table, wrong=[(j, c) for j in "xy" for c in "AB"]))
        self.assertEqual([one["winner"], two["winner"], every["winner"]], ["A", "B", "A"])
        self.assertEqual(two["excluded"], ["A"])

    def test_candidate_without_ballots_and_no_ballots(self):
        self.assertEqual(tally("AB", ballots({"x": {"B": 0.0}}))["winner"], "B")
        self.assertEqual(tally("AB", {})["winner"], "A")


if __name__ == "__main__":
    unittest.main()

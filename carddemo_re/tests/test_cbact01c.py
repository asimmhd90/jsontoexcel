#!/usr/bin/env python3
"""Tests for the reverse-engineered CBACT01C.

The interesting ones run the program against the real ``acctdata.txt``
shipped with CardDemo. If that file is not reachable the tests fall back to
a synthetic account file built to the same recovered layout, so the suite
runs anywhere.
"""

import contextlib
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cbact01c import (  # noqa: E402
    ABEND_CODE,
    ACCOUNT_RECORD_LAYOUT,
    DISPLAY_LINES,
    MSG_ABEND,
    MSG_END,
    MSG_ERR_OPEN,
    MSG_SEPARATOR,
    MSG_START,
    RECORD_LENGTH,
    Abend,
    AccountRecord,
    AcctFile,
    Cbact01c,
    decode_signed_display,
    main,
    resolve_acctfile,
)

HERE = os.path.dirname(os.path.abspath(__file__))
CARDDEMO_ACCTDATA = os.environ.get(
    "CARDDEMO_ACCTDATA",
    "/home/user/aws-samples/aws-mainframe-modernization-carddemo"
    "/app/data/ASCII/acctdata.txt",
)

# Two records in the recovered 300-byte layout, used when the real file is
# not available. Fields are laid out by offset, so this doubles as a check
# that the layout table is self-consistent.
SYNTHETIC = [
    ("00000000002", "Y", "00000001580{", "00000061300{", "00000054480{",
     "2013-06-19", "2024-08-11", "2024-08-11", "00000000000{", "00000000000{",
     "A000000000", "          "),
    ("00000000001", "N", "00000001940{", "00000020200{", "00000010200{",
     "2014-11-20", "2025-05-20", "2025-05-20", "00000000000{", "00000000000{",
     "A000000000", "GRP0000001"),
]


def build_record(values):
    raw = "".join(values)
    return raw + " " * (RECORD_LENGTH - len(raw))


def write_synthetic(path, records=SYNTHETIC):
    with open(path, "w") as fh:
        for values in records:
            fh.write(build_record(values) + "\n")
    return path


def run(path, **kwargs):
    program = Cbact01c(acctfile=AcctFile(path, **kwargs))
    return program, program.run()


class TestRecordLayout(unittest.TestCase):
    """The layout recovered from 1100-DISPLAY-ACCT-RECORD."""

    def test_layout_is_contiguous_and_300_bytes(self):
        offset = 0
        for name, off, length in ACCOUNT_RECORD_LAYOUT:
            self.assertEqual(off, offset, f"{name} starts at the wrong offset")
            offset += length
        self.assertEqual(offset, RECORD_LENGTH)

    def test_addr_zip_is_present_but_never_displayed(self):
        names = {name for name, _, _ in ACCOUNT_RECORD_LAYOUT}
        displayed = {field for _, field in DISPLAY_LINES}
        self.assertIn("ACCT-ADDR-ZIP", names)
        self.assertNotIn("ACCT-ADDR-ZIP", displayed)
        self.assertNotIn("FILLER", displayed)

    def test_display_labels_are_25_bytes(self):
        for label, _ in DISPLAY_LINES:
            self.assertEqual(len(label), 25, repr(label))
            self.assertTrue(label.endswith(":"))

    def test_field_extraction(self):
        record = AccountRecord(build_record(SYNTHETIC[1]))
        self.assertEqual(record.field("ACCT-ID"), "00000000001")
        self.assertEqual(record.field("ACCT-ACTIVE-STATUS"), "N")
        self.assertEqual(record.field("ACCT-CURR-BAL"), "00000001940{")
        self.assertEqual(record.field("ACCT-ADDR-ZIP"), "A000000000")
        self.assertEqual(record.field("ACCT-GROUP-ID"), "GRP0000001")

    def test_wrong_length_record_rejected(self):
        with self.assertRaises(ValueError):
            AccountRecord("too short")


class TestSignedDisplay(unittest.TestCase):
    """Zoned-decimal helper. The program prints raw bytes; this decodes them."""

    def test_positive_overpunch(self):
        self.assertEqual(decode_signed_display("00000001940{"), 194.00)
        self.assertEqual(decode_signed_display("00000000001A"), 0.11)

    def test_negative_overpunch(self):
        self.assertEqual(decode_signed_display("00000001940}"), -194.00)
        self.assertEqual(decode_signed_display("00000000001J"), -0.11)

    def test_unsigned_trailing_digit(self):
        self.assertEqual(decode_signed_display("000000019400"), 194.00)

    def test_rejects_junk(self):
        with self.assertRaises(ValueError):
            decode_signed_display("00000001940*")


class TestHappyPath(unittest.TestCase):
    """A full run: open, read to EOF, display, close."""

    @classmethod
    def setUpClass(cls):
        if os.path.exists(CARDDEMO_ACCTDATA):
            cls.path = CARDDEMO_ACCTDATA
            cls.real_data = True
        else:
            cls.path = os.path.join(HERE, "_acctdata.txt")
            write_synthetic(cls.path)
            cls.real_data = False

    @classmethod
    def tearDownClass(cls):
        if not cls.real_data and os.path.exists(cls.path):
            os.remove(cls.path)

    def test_program_runs_and_brackets_its_output(self):
        _, out = run(self.path)
        self.assertEqual(out[0], MSG_START)
        self.assertEqual(out[-1], MSG_END)

    def test_line_count_matches_record_count(self):
        with open(self.path) as fh:
            records = sum(1 for line in fh if line.strip())
        _, out = run(self.path)
        # START + per record (11 fields + separator + raw record) + END
        self.assertEqual(len(out), 1 + records * (len(DISPLAY_LINES) + 2) + 1)

    def test_first_record_block_is_byte_exact(self):
        _, out = run(self.path)
        block = out[1:1 + len(DISPLAY_LINES) + 1]
        for line, (label, _) in zip(block, DISPLAY_LINES):
            self.assertTrue(line.startswith(label), line)
        self.assertEqual(block[-1], MSG_SEPARATOR)
        self.assertEqual(len(MSG_SEPARATOR), 49)

    def test_raw_record_line_is_the_full_300_bytes(self):
        _, out = run(self.path)
        raw_line = out[1 + len(DISPLAY_LINES) + 1]
        self.assertEqual(len(raw_line), RECORD_LENGTH)

    def test_ends_cleanly_at_eof(self):
        program, _ = run(self.path)
        self.assertEqual(program.end_of_file, "Y")
        self.assertEqual(program.io_status, "00")   # set by the close

    @unittest.skipUnless(os.path.exists(CARDDEMO_ACCTDATA),
                         "CardDemo acctdata.txt not available")
    def test_shipped_data_first_account(self):
        _, out = run(CARDDEMO_ACCTDATA)
        self.assertEqual(out[1], "ACCT-ID                 :00000000001")
        self.assertEqual(out[2], "ACCT-ACTIVE-STATUS      :Y")
        self.assertEqual(out[3], "ACCT-CURR-BAL           :00000001940{")
        self.assertEqual(decode_signed_display(out[3][25:]), 194.00)

    @unittest.skipUnless(os.path.exists(CARDDEMO_ACCTDATA),
                         "CardDemo acctdata.txt not available")
    def test_shipped_data_has_50_accounts(self):
        _, out = run(CARDDEMO_ACCTDATA)
        self.assertEqual(out.count(MSG_SEPARATOR), 50)
        self.assertEqual(len(out), 652)


class TestKsdsOrdering(unittest.TestCase):
    """READ NEXT on a KSDS returns ascending key order."""

    def setUp(self):
        self.path = write_synthetic(os.path.join(HERE, "_unsorted.txt"))

    def tearDown(self):
        os.remove(self.path)

    def test_key_order_is_the_default(self):
        _, out = run(self.path)
        ids = [line[25:] for line in out if line.startswith("ACCT-ID ")]
        self.assertEqual(ids, ["00000000001", "00000000002"])

    def test_file_order_can_be_forced(self):
        _, out = run(self.path, key_order=False)
        ids = [line[25:] for line in out if line.startswith("ACCT-ID ")]
        self.assertEqual(ids, ["00000000002", "00000000001"])


class TestErrorPaths(unittest.TestCase):
    """0000-ACCTFILE-OPEN -> 9910-DISPLAY-IO-STATUS -> 9999-ABEND-PROGRAM."""

    def test_missing_file_abends_with_u999(self):
        program = Cbact01c(acctfile=AcctFile("/nonexistent/ACCTFILE"))
        with self.assertRaises(Abend) as ctx:
            program.run()
        self.assertEqual(ctx.exception.abcode, ABEND_CODE)
        self.assertEqual(ctx.exception.timing, 0)
        self.assertEqual(program.io_status, "35")
        self.assertEqual(program.sysout, [
            MSG_START,
            MSG_ERR_OPEN,
            "FILE STATUS IS: NNNN0035",
            MSG_ABEND,
        ])

    def test_bad_record_length_reports_status_04(self):
        path = os.path.join(HERE, "_short.txt")
        with open(path, "w") as fh:
            fh.write("00000000001Y\n")
        try:
            program = Cbact01c(acctfile=AcctFile(path))
            with self.assertRaises(Abend):
                program.run()
            self.assertEqual(program.io_status, "04")
            self.assertIn("FILE STATUS IS: NNNN0004", program.sysout)
        finally:
            os.remove(path)

    def test_empty_file_produces_no_records(self):
        path = os.path.join(HERE, "_empty.txt")
        open(path, "w").close()
        try:
            _, out = run(path)
            self.assertEqual(out, [MSG_START, MSG_END])
        finally:
            os.remove(path)


class TestDisplayIoStatus(unittest.TestCase):
    """9910-DISPLAY-IO-STATUS, both arms of the IF."""

    def _status_line(self, io_status):
        program = Cbact01c(acctfile=AcctFile("unused"))
        program.io_status = io_status
        program.display_io_status()
        return program.sysout[-1]

    def test_numeric_status_is_zero_padded(self):
        self.assertEqual(self._status_line("00"), "FILE STATUS IS: NNNN0000")
        self.assertEqual(self._status_line("10"), "FILE STATUS IS: NNNN0010")
        self.assertEqual(self._status_line("35"), "FILE STATUS IS: NNNN0035")

    def test_status_9x_uses_the_binary_second_byte(self):
        # IO-STAT1 '9' kept as-is, IO-STAT2 taken as a binary value.
        self.assertEqual(self._status_line("9" + chr(41)),
                         "FILE STATUS IS: NNNN9041")
        self.assertEqual(self._status_line("9" + chr(7)),
                         "FILE STATUS IS: NNNN9007")

    def test_non_numeric_status_takes_the_same_branch(self):
        self.assertEqual(self._status_line("A" + chr(5)),
                         "FILE STATUS IS: NNNNA005")

    def test_placeholder_literal_is_preserved(self):
        # The binary moves 20 bytes of 'FILE STATUS IS: NNNN' and then
        # appends the 4-byte status, so 'NNNN' really is printed.
        self.assertIn("NNNN", self._status_line("00"))


class TestCli(unittest.TestCase):

    def test_dd_name_resolution(self):
        os.environ.pop("dd_ACCTFILE", None)
        self.assertEqual(resolve_acctfile("/tmp/x"), "/tmp/x")
        os.environ["dd_ACCTFILE"] = "/tmp/from-env"
        try:
            self.assertEqual(resolve_acctfile(None), "/tmp/from-env")
            self.assertEqual(resolve_acctfile("/tmp/explicit"), "/tmp/explicit")
        finally:
            del os.environ["dd_ACCTFILE"]

    @staticmethod
    def _quiet_main(argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_main_returns_zero_on_success(self):
        path = write_synthetic(os.path.join(HERE, "_cli.txt"))
        try:
            rc, out, _ = self._quiet_main([path])
            self.assertEqual(rc, 0)
            self.assertTrue(out.startswith(MSG_START))
        finally:
            os.remove(path)

    def test_main_returns_abend_code_on_failure(self):
        rc, out, err = self._quiet_main(["/nonexistent/ACCTFILE"])
        self.assertEqual(rc, ABEND_CODE & 0xFF)
        self.assertIn(MSG_ABEND, out)
        self.assertIn(f"U{ABEND_CODE:04d}", err)


if __name__ == "__main__":
    unittest.main(verbosity=2)

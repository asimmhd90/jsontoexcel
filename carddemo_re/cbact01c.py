#!/usr/bin/env python3
"""CBACT01C - account master file reader.

A Python reimplementation of the CardDemo batch program ``CBACT01C``,
reconstructed by static analysis of the shipped x86-64 binary
``loadlib/CBACT01C.so`` from ``samples/m2/mf/CardDemo_runtime.zip`` in
aws-samples/aws-mainframe-modernization-carddemo.

Everything in here - the record layout, the display labels, the paragraph
structure, the file-status handling and the abend code - was recovered from
the binary. See ``RE-NOTES.md`` for the evidence behind each constant, and
``tools/extract_layout.py`` to regenerate the tables from the .so.

The original is a Micro Focus COBOL program that opens the VSAM KSDS
ACCTFILE, reads it sequentially, and displays every record. This module
reproduces its SYSOUT byte for byte.
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field
from typing import Callable, Iterator, List, Optional, Sequence, Tuple

# --------------------------------------------------------------------------
# Recovered constants
# --------------------------------------------------------------------------

#: Length of one ACCOUNT-RECORD. From the ``mov $0x12c,%ecx`` that copies the
#: FD record area into WORKING-STORAGE at 0x1693, and the same 300-byte move
#: feeding ``DISPLAY ACCOUNT-RECORD`` at 0x116d.
RECORD_LENGTH = 300

#: Program name, from the ``cbi_name`` symbol and the START/END literals.
PROGRAM_NAME = "CBACT01C"

#: Abend code passed to CEE3ABD. From ``movl $0xe7030000,0x270(%r13)`` at
#: 0x3574 - big-endian 0x000003e7 = 999.
ABEND_CODE = 999

#: CEE3ABD timing code, ``movl $0x0,0x278(%r13)`` at 0x3569.
ABEND_TIMING = 0

# Literal pool at ``constant_data`` (0x3b80). Offsets in the comments.
MSG_START = "START OF EXECUTION OF PROGRAM CBACT01C"       # +0x328
MSG_END = "END OF EXECUTION OF PROGRAM CBACT01C"           # +0x300
MSG_ERR_OPEN = "ERROR OPENING ACCTFILE"                    # +0x2e8
MSG_ERR_READ = "ERROR READING ACCOUNT FILE"                # +0x2c0
MSG_ERR_CLOSE = "ERROR CLOSING ACCOUNT FILE"               # +0x100
MSG_ABEND = "ABENDING PROGRAM"                             # +0xd8
MSG_SEPARATOR = "-" * 49                                   # +0x128
#: Note the stray 'NNNN' placeholder: the binary moves 20 bytes of this
#: literal and *then* appends the 4-byte IO-STATUS-04, so the placeholder is
#: printed as well as the real status. Reproduced verbatim.
MSG_FILE_STATUS = "FILE STATUS IS: NNNN"                   # +0xe8

#: Field name, offset within ACCOUNT-RECORD, length. Offsets are the
#: ``0x110(%r13)``-relative addresses of each source operand in
#: 1100-DISPLAY-ACCT-RECORD; ACCT-ADDR-ZIP is never displayed and shows up
#: only as the 10-byte gap between ACCT-CURR-CYC-DEBIT and ACCT-GROUP-ID.
ACCOUNT_RECORD_LAYOUT: Tuple[Tuple[str, int, int], ...] = (
    ("ACCT-ID", 0, 11),
    ("ACCT-ACTIVE-STATUS", 11, 1),
    ("ACCT-CURR-BAL", 12, 12),
    ("ACCT-CREDIT-LIMIT", 24, 12),
    ("ACCT-CASH-CREDIT-LIMIT", 36, 12),
    ("ACCT-OPEN-DATE", 48, 10),
    ("ACCT-EXPIRAION-DATE", 58, 10),
    ("ACCT-REISSUE-DATE", 68, 10),
    ("ACCT-CURR-CYC-CREDIT", 78, 12),
    ("ACCT-CURR-CYC-DEBIT", 90, 12),
    ("ACCT-ADDR-ZIP", 102, 10),
    ("ACCT-GROUP-ID", 112, 10),
    ("FILLER", 122, 178),
)

#: The 25-byte display labels, in the order the binary emits them, paired
#: with the field each one is followed by. Taken verbatim from the literal
#: pool; the trailing ':' is part of the literal.
DISPLAY_LINES: Tuple[Tuple[str, str], ...] = (
    ("ACCT-ID                 :", "ACCT-ID"),
    ("ACCT-ACTIVE-STATUS      :", "ACCT-ACTIVE-STATUS"),
    ("ACCT-CURR-BAL           :", "ACCT-CURR-BAL"),
    ("ACCT-CREDIT-LIMIT       :", "ACCT-CREDIT-LIMIT"),
    ("ACCT-CASH-CREDIT-LIMIT  :", "ACCT-CASH-CREDIT-LIMIT"),
    ("ACCT-OPEN-DATE          :", "ACCT-OPEN-DATE"),
    ("ACCT-EXPIRAION-DATE     :", "ACCT-EXPIRAION-DATE"),
    ("ACCT-REISSUE-DATE       :", "ACCT-REISSUE-DATE"),
    ("ACCT-CURR-CYC-CREDIT    :", "ACCT-CURR-CYC-CREDIT"),
    ("ACCT-CURR-CYC-DEBIT     :", "ACCT-CURR-CYC-DEBIT"),
    ("ACCT-GROUP-ID           :", "ACCT-GROUP-ID"),
)

# APPL-RESULT values, from the immediates stored into 0x260(%r13).
APPL_AOK = 0
APPL_EOF = 16
APPL_ERROR = 12
APPL_INIT = 8

# EXTFH opcodes seen at each call site, kept for documentation.
EXTFH_OPEN_INPUT = 0xFA00
EXTFH_READ_NEXT = 0xFAF5
EXTFH_WRITE = 0xFAF3
EXTFH_CLOSE = 0xFA80


class Abend(Exception):
    """Raised in place of the CEE3ABD call in 9999-ABEND-PROGRAM."""

    def __init__(self, abcode: int = ABEND_CODE, timing: int = ABEND_TIMING):
        super().__init__(f"U{abcode:04d}")
        self.abcode = abcode
        self.timing = timing


# --------------------------------------------------------------------------
# Record access
# --------------------------------------------------------------------------


@dataclass
class AccountRecord:
    """One 300-byte ACCOUNT-RECORD, kept as raw text like COBOL storage."""

    raw: str

    def __post_init__(self) -> None:
        if len(self.raw) != RECORD_LENGTH:
            raise ValueError(
                f"ACCOUNT-RECORD must be {RECORD_LENGTH} bytes, got {len(self.raw)}"
            )

    def field(self, name: str) -> str:
        """Return a field exactly as stored - no trimming, no sign decoding."""
        for fname, off, length in ACCOUNT_RECORD_LAYOUT:
            if fname == name:
                return self.raw[off:off + length]
        raise KeyError(name)

    @property
    def key(self) -> str:
        """ACCT-ID, the KSDS primary key."""
        return self.field("ACCT-ID")

    def as_dict(self) -> dict:
        return {n: self.raw[o:o + l] for n, o, l in ACCOUNT_RECORD_LAYOUT}


#: Signed-DISPLAY overpunch table for the trailing byte of a PIC S9(n)Vnn
#: field. The binary never decodes these - it moves the raw bytes to SYSOUT -
#: so this is provided only for callers that want the numeric value.
_OVERPUNCH_POSITIVE = {c: d for d, c in enumerate("{ABCDEFGHI")}
_OVERPUNCH_NEGATIVE = {c: d for d, c in enumerate("}JKLMNOPQR")}


def decode_signed_display(value: str, decimals: int = 2) -> float:
    """Decode a zoned-decimal PIC S9(n)V99 DISPLAY field to a number.

    Not used by the program itself; exposed because the raw form
    (``00000001940{``) is unreadable on its own.
    """
    digits, last = value[:-1], value[-1]
    if last in _OVERPUNCH_POSITIVE:
        sign, final = 1, _OVERPUNCH_POSITIVE[last]
    elif last in _OVERPUNCH_NEGATIVE:
        sign, final = -1, _OVERPUNCH_NEGATIVE[last]
    elif last.isdigit():
        sign, final = 1, int(last)
    else:
        raise ValueError(f"not a zoned-decimal field: {value!r}")
    whole = int(digits + str(final)) if digits.strip() else final
    return sign * whole / (10 ** decimals)


class AcctFile:
    """Stand-in for the EXTFH-managed ACCTFILE (VSAM KSDS, ACCT-ID key).

    Reading a KSDS sequentially returns records in ascending key order, which
    is what ``key_order`` reproduces. The shipped ``acctdata.txt`` is already
    in key order, so it makes no difference there.
    """

    def __init__(self, path: str, key_order: bool = True):
        self.path = path
        self.key_order = key_order
        self._records: List[AccountRecord] = []
        self._pos = 0
        self._open = False

    # -- file status -------------------------------------------------------
    def open_input(self) -> str:
        """Return the two-character COBOL file status."""
        try:
            with open(self.path, "r", newline="") as fh:
                data = fh.read()
        except FileNotFoundError:
            return "35"          # open of a non-optional missing file
        except IsADirectoryError:
            return "37"
        except PermissionError:
            return "37"

        try:
            records = list(self._split(data))
        except ValueError:
            return "04"          # record length mismatch

        if self.key_order:
            records.sort(key=lambda r: r.key)
        self._records = records
        self._pos = 0
        self._open = True
        return "00"

    @staticmethod
    def _split(data: str) -> Iterator[AccountRecord]:
        """Accept both fixed 300-byte records and newline-terminated lines."""
        if not data:
            return
        if len(data) % RECORD_LENGTH == 0 and "\n" not in data:
            for i in range(0, len(data), RECORD_LENGTH):
                yield AccountRecord(data[i:i + RECORD_LENGTH])
            return
        for line in data.split("\n"):
            if line == "":
                continue
            line = line.rstrip("\r")
            if len(line) != RECORD_LENGTH:
                raise ValueError(f"record length {len(line)} != {RECORD_LENGTH}")
            yield AccountRecord(line)

    def read_next(self) -> Tuple[str, Optional[AccountRecord]]:
        if not self._open:
            return "47", None    # read attempted on a file not open for input
        if self._pos >= len(self._records):
            return "10", None    # end of file
        record = self._records[self._pos]
        self._pos += 1
        return "00", record

    def close(self) -> str:
        if not self._open:
            return "42"          # close of a file not open
        self._open = False
        return "00"


# --------------------------------------------------------------------------
# The program
# --------------------------------------------------------------------------


@dataclass
class Cbact01c:
    """CBACT01C, paragraph for paragraph.

    ``run()`` returns the SYSOUT lines it produced; pass ``writer`` to stream
    them instead.
    """

    acctfile: AcctFile
    writer: Optional[Callable[[str], None]] = None

    # WORKING-STORAGE
    io_status: str = "00"          # IO-STATUS      PIC X(02)
    end_of_file: str = "N"         # END-OF-FILE    PIC X(01) VALUE 'N'
    appl_result: int = APPL_INIT   # APPL-RESULT    PIC S9(09) COMP
    account_record: Optional[AccountRecord] = None
    sysout: List[str] = field(default_factory=list)

    # -- DISPLAY ----------------------------------------------------------
    def _display(self, line: str) -> None:
        """One DISPLAY statement: build the line, write it to SYSOUT."""
        self.sysout.append(line)
        if self.writer is not None:
            self.writer(line)

    @property
    def appl_aok(self) -> bool:
        return self.appl_result == APPL_AOK

    @property
    def appl_eof(self) -> bool:
        return self.appl_result == APPL_EOF

    # -- PROCEDURE DIVISION -----------------------------------------------
    def run(self) -> List[str]:
        self._display(MSG_START)                                    # line 71
        self.open_acctfile()                                        # line 72
        while self.end_of_file != "Y":                              # line 74
            if self.end_of_file == "N":                             # line 75
                self.get_next()                                     # line 76
                if self.end_of_file == "N":                         # line 77
                    self._display(self.account_record.raw)          # line 78
        self.close_acctfile()                                       # line 83
        self._display(MSG_END)                                      # line 85
        return self.sysout                                          # GOBACK

    # 0000-ACCTFILE-OPEN
    def open_acctfile(self) -> None:
        self.appl_result = APPL_INIT
        self.io_status = self.acctfile.open_input()
        self.appl_result = APPL_AOK if self.io_status == "00" else APPL_ERROR
        if self.appl_aok:
            return
        self._display(MSG_ERR_OPEN)
        self.display_io_status()
        self.abend_program()

    # 1000-ACCTFILE-GET-NEXT
    def get_next(self) -> None:
        self.io_status, record = self.acctfile.read_next()
        if self.io_status == "00":
            self.account_record = record
            self.appl_result = APPL_AOK
            self.display_acct_record()
        elif self.io_status == "10":
            self.appl_result = APPL_EOF
        else:
            self.appl_result = APPL_ERROR

        if self.appl_aok:
            return
        if self.appl_eof:
            self.end_of_file = "Y"
            return
        self._display(MSG_ERR_READ)
        self.display_io_status()
        self.abend_program()

    # 1100-DISPLAY-ACCT-RECORD
    def display_acct_record(self) -> None:
        record = self.account_record
        for label, field_name in DISPLAY_LINES:
            self._display(label + record.field(field_name))
        self._display(MSG_SEPARATOR)

    # 9000-ACCTFILE-CLOSE
    def close_acctfile(self) -> None:
        self.appl_result = APPL_INIT
        self.io_status = self.acctfile.close()
        self.appl_result = APPL_AOK if self.io_status == "00" else APPL_ERROR
        if self.appl_aok:
            return
        self._display(MSG_ERR_CLOSE)
        self.display_io_status()
        self.abend_program()

    # 9910-DISPLAY-IO-STATUS
    def display_io_status(self) -> None:
        status = self.io_status
        if not status.isdigit() or status[0] == "9":
            # IO-STAT1, then IO-STAT2 taken as a binary halfword and
            # redisplayed as three decimal digits.
            io_status_04 = status[0] + f"{ord(status[1]) % 1000:03d}"
        else:
            io_status_04 = "00" + status        # '0000' with (3:2) replaced
        self._display(MSG_FILE_STATUS + io_status_04)

    # 9999-ABEND-PROGRAM
    def abend_program(self) -> None:
        self._display(MSG_ABEND)
        raise Abend(ABEND_CODE, ABEND_TIMING)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def resolve_acctfile(explicit: Optional[str]) -> str:
    """Mimic the Micro Focus ``dd_<name>`` assignment for ASSIGN TO ACCTFILE."""
    if explicit:
        return explicit
    for var in ("dd_ACCTFILE", "DD_ACCTFILE", "ACCTFILE"):
        value = os.environ.get(var)
        if value:
            return value
    return "ACCTFILE"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="CBACT01C - read and print the account master file.",
    )
    parser.add_argument(
        "acctfile", nargs="?",
        help="path to ACCTFILE; defaults to $dd_ACCTFILE, then ./ACCTFILE",
    )
    parser.add_argument(
        "--no-key-order", action="store_true",
        help="read records in file order instead of KSDS key order",
    )
    args = parser.parse_args(argv)

    path = resolve_acctfile(args.acctfile)
    program = Cbact01c(
        acctfile=AcctFile(path, key_order=not args.no_key_order),
        writer=lambda line: print(line),
    )
    try:
        program.run()
    except Abend as abend:
        print(f"CEE3250S The system or user abend U{abend.abcode:04d} was issued.",
              file=sys.stderr)
        return abend.abcode & 0xFF      # 999 does not fit an exit status
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

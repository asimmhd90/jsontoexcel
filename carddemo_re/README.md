# carddemo_re — CBACT01C in Python

A Python reimplementation of the CardDemo mainframe batch program
`CBACT01C`, recovered from the compiled Micro Focus binary
`loadlib/CBACT01C.so` (shipped inside `samples/m2/mf/CardDemo_runtime.zip`
in [aws-samples/aws-mainframe-modernization-carddemo][repo]).

`CBACT01C` opens the account master VSAM KSDS, reads it sequentially, and
prints every record — first field by field, then as one raw 300-byte line.

[repo]: https://github.com/aws-samples/aws-mainframe-modernization-carddemo

## Layout

| Path | What it is |
|---|---|
| `cbact01c.py` | the reimplementation, paragraph for paragraph |
| `tools/extract_layout.py` | static-analysis tool that recovers the structure from the `.so` |
| `tests/test_cbact01c.py` | 28 tests, run against the real `acctdata.txt` when available |
| `RE-NOTES.md` | where every recovered constant came from |

## Running it

```sh
python3 cbact01c.py path/to/acctdata.txt

# or the Micro Focus way, via the dd_ name the COBOL ASSIGN clause uses
dd_ACCTFILE=path/to/acctdata.txt python3 cbact01c.py
```

Accepts both fixed 300-byte records and the newline-terminated form used by
`app/data/ASCII/acctdata.txt`. Output on the shipped 50-record file is 652
lines:

```
START OF EXECUTION OF PROGRAM CBACT01C
ACCT-ID                 :00000000001
ACCT-ACTIVE-STATUS      :Y
ACCT-CURR-BAL           :00000001940{
...
-------------------------------------------------
00000000001Y00000001940{00000020200{...
...
END OF EXECUTION OF PROGRAM CBACT01C
```

Balances print in their raw zoned-decimal form because that is what the
COBOL `DISPLAY` of a `PIC S9(10)V99` does — `00000001940{` is `194.00`, the
trailing `{` being the `+0` overpunch. `decode_signed_display()` converts
them if you want numbers.

On a missing or malformed file the program follows the original's error
path: `ERROR OPENING ACCTFILE`, the file status, `ABENDING PROGRAM`, then a
U0999 abend (exit status 231, since 999 does not fit in a POSIX exit code).

## Tests

```sh
python3 -m unittest discover -s tests -v
```

Set `CARDDEMO_ACCTDATA` to point at a real `acctdata.txt`; without it the
suite builds synthetic records to the same recovered layout and skips the
few assertions that depend on the shipped data.

## Fidelity

Verified against `app/cbl/CBACT01C.cbl` after the fact — layout, labels,
control flow and error handling all match. Note that the binary is a
2023-04-20 (v1.0-era) build and today's source has grown three more output
files; this code follows the binary. See `RE-NOTES.md`.

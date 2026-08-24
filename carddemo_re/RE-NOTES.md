# Reverse engineering CBACT01C

`cbact01c.py` is a Python reimplementation of the CardDemo batch program
`CBACT01C`, reconstructed by static analysis of the compiled binary that
ships with the AWS sample. This file records where every constant came from,
so the work can be checked.

## The subject

| | |
|---|---|
| Source archive | `samples/m2/mf/CardDemo_runtime.zip` in [aws-samples/aws-mainframe-modernization-carddemo](https://github.com/aws-samples/aws-mainframe-modernization-carddemo) |
| Member | `loadlib/CBACT01C.so` — 27,624 bytes |
| Type | ELF 64-bit LSB shared object, x86-64, dynamically linked, **not stripped**, with DWARF |
| Producer | `Micro Focus COBOL Code Generator`, `DW_AT_language: Cobol 85` |
| Build stamp | `@(#)CBACT01C 2023042016394678 GKR-098700000A0  COIL NCG 7.0.0.98` |
| Original path | `/home/ec2-user/src/aws-mainframe-modernization-carddemo/app/cbl` (`DW_AT_comp_dir`) |

The `.so` cannot be executed here — it imports `EXTFH`, `CEE3ABD`,
`CBL_FILE_ERROR`, `OUTDDFH` and `_mFg*` from the proprietary Micro Focus
runtime (`/opt/microfocus/VisualCOBOL/lib` is in its RUNPATH). Everything
below is static analysis only.

## What made this tractable

The Micro Focus code generator leaves a lot behind:

1. **Paragraph names survive as local ELF symbols.** `nm -n` gives the whole
   procedure division outline, in order.
2. **DWARF line numbers survive**, mapping each address back to a line in
   `CBACT01C.cbl` — so the statement boundaries are exact even though no
   variable names are emitted.
3. **The literal pool is plain text** in `.rodata` at the `constant_data`
   symbol, and every `DISPLAY` is a `memcpy`-style call with the literal
   address and its length in registers.
4. **Data items are register-relative offsets** into `bss_data` (`%r13`) —
   consistent enough that field boundaries fall out of the move lengths.

## Recovered program outline

From `nm -n CBACT01C.so`:

```
0xd70   CBACT01C                        entry point
0xf84   CBACT01C:0x0                    PROCEDURE DIVISION body
0x142b  CBACT01C:0000-ACCTFILE-OPEN
0x164a  CBACT01C:1000-ACCTFILE-GET-NEXT
0x18aa  CBACT01C:1100-DISPLAY-ACCT-RECORD
0x2da9  CBACT01C:9000-ACCTFILE-CLOSE
0x2fd3  CBACT01C:9910-DISPLAY-IO-STATUS
0x3406  CBACT01C:9999-ABEND-PROGRAM
```

Six paragraphs, one file. Cross-referencing the DWARF line table with the
control flow in `CBACT01C:0x0` gives the main body:

| Line | Address | Statement |
|---|---|---|
| 71 | 0xf8d | `DISPLAY 'START OF EXECUTION OF PROGRAM CBACT01C'` |
| 72 | 0x10ec | `PERFORM 0000-ACCTFILE-OPEN` |
| 74 | 0x10f1 | `PERFORM UNTIL END-OF-FILE = 'Y'` — `cmpb $0x59,0x268(%r13)` |
| 75 | 0x1100 | `IF END-OF-FILE = 'N'` — `cmpb $0x4e,...` |
| 76 | 0x110e | `PERFORM 1000-ACCTFILE-GET-NEXT` |
| 77 | 0x1113 | `IF END-OF-FILE = 'N'` |
| 78 | 0x1121 | `DISPLAY ACCOUNT-RECORD` — a 300-byte (`$0x12c`) move |
| 83 | 0x1289 | `PERFORM 9000-ACCTFILE-CLOSE` |
| 85 | 0x128e | `DISPLAY 'END OF EXECUTION OF PROGRAM CBACT01C'` |
| 87 | 0x13ed | `GOBACK` |

## Record layout

`1100-DISPLAY-ACCT-RECORD` emits pairs of moves: a 25-byte literal label,
then N bytes from `bss_data`. The field offsets are contiguous, so the
record layout falls out directly. `tools/extract_layout.py` regenerates
this table from the binary:

| Offset | Len | Field | Evidence |
|---|---|---|---|
| 0 | 11 | ACCT-ID | `lea 0x110(%r13)`, `mov $0xb,%edx` @0x1968 |
| 11 | 1 | ACCT-ACTIVE-STATUS | bss+283, len 1 @0x1b30 |
| 12 | 12 | ACCT-CURR-BAL | bss+284, len 12 @0x1cf7 |
| 24 | 12 | ACCT-CREDIT-LIMIT | bss+296 @0x1ebf |
| 36 | 12 | ACCT-CASH-CREDIT-LIMIT | bss+308 @0x2087 |
| 48 | 10 | ACCT-OPEN-DATE | bss+320 @0x224f |
| 58 | 10 | ACCT-EXPIRAION-DATE | bss+330 @0x2417 (typo is in the original) |
| 68 | 10 | ACCT-REISSUE-DATE | bss+340 @0x25df |
| 78 | 12 | ACCT-CURR-CYC-CREDIT | bss+350 @0x27a7 |
| 90 | 12 | ACCT-CURR-CYC-DEBIT | bss+362 @0x296f |
| 102 | 10 | *(never displayed)* | the 10-byte gap between bss+374 and bss+384 |
| 112 | 10 | ACCT-GROUP-ID | bss+384 @0x2b37 |
| 122 | 178 | FILLER | balance of the 300-byte record |

The total, 300, is confirmed independently by the `mov $0x12c,%ecx` that
copies the FD record area into working storage at 0x1693 and by the
300-byte `DISPLAY ACCOUNT-RECORD` move at 0x116d.

The undisplayed 10 bytes at offset 102 are a real field, not padding — the
shipped `acctdata.txt` has `A000000000` there while ACCT-GROUP-ID is blank.

## File handling

All I/O goes through `EXTFH`, with the operation code in a two-byte literal
passed as the first argument:

| Opcode | Address of literal | Operation |
|---|---|---|
| `0xFA00` | `constant_data+0x2fe` | OPEN INPUT |
| `0xFAF5` | `constant_data+0x2e2` | READ NEXT (sequential) |
| `0xFAF3` | inline `mov $0xfaf3` | WRITE (every DISPLAY, via `OUTDDFH`) |
| `0xFA80` | `constant_data+0x0` | CLOSE |

`READ NEXT` on top of the KSDS is why the reimplementation returns records
in ACCT-ID order by default.

`APPL-RESULT` lives at `0x260(%r13)` and is set from immediates — 8 on
entry to a paragraph, 0 on `'00'`, 16 on `'10'`, 12 otherwise. Those are the
88-level values `APPL-AOK` and `APPL-EOF`.

## `9910-DISPLAY-IO-STATUS`

The condition at 0x2fe8 is a `_tMc0106(ptr, 2)` numeric class test followed
by `cmpb $0x39` — `IF IO-STATUS NOT NUMERIC OR IO-STAT1 = '9'`.

The true arm keeps `IO-STAT1`, then zeroes a binary halfword at `0x250`,
stores `IO-STAT2` into its low byte, takes it mod 1000 (`_tMcremU` with
`$0x3e8`) and converts to three decimal digits (`_cv3b2d`) — so a `9x`
status prints its second byte as a *number*. The false arm stores the
literal `'0000'` (`mov $0x30303030`) and overlays the two status characters
at position 3.

Both arms then move 20 bytes of the literal `'FILE STATUS IS: NNNN'` and
append the 4-byte result. The `NNNN` placeholder is never overwritten — it
is genuinely printed, followed by the real status. Reproduced verbatim.

## `9999-ABEND-PROGRAM`

`DISPLAY 'ABENDING PROGRAM'`, then `movl $0x0,0x278(%r13)` (TIMING) and
`movl $0xe7030000,0x270(%r13)` — big-endian `0x000003e7` = **999** — before
`call CEE3ABD`. So the program abends U0999.

## Validation

After the reconstruction was complete it was checked against
`app/cbl/CBACT01C.cbl` in the repository. Every recovered item matches: the
paragraph names, the display labels, the record layout (identical to
`app/cpy/CVACT01Y.cpy`, including `ACCT-ADDR-ZIP` as the undisplayed field),
the `9910` logic, and the `'FILE STATUS IS: NNNN'` quirk.

**One real difference, and it is in the binary's favour:** the current
source has grown past the binary. `CBACT01C.cbl` at HEAD is tagged
`CardDemo_v2.0-25-gdb72e6b-235` (2025-04-29) and adds three more files
(`OUTFILE`, `ARRY-FILE`, `VBRC-FILE`) with paragraphs `2000-`, `3000-`,
`4000-`, `1300-`, `1350-`, `1400-`, `1450-`. None of those exist in the
2023-04-20 binary. The shipped `CardDemo_runtime.zip` is a v1.0-era build,
so this Python matches the binary, not today's source.

## Reproducing

```
unzip samples/m2/mf/CardDemo_runtime.zip 'loadlib/*'
python3 tools/extract_layout.py loadlib/CBACT01C.so
```

Needs `objdump`, `nm` and `readelf` from binutils.

# Auth seed

`common_passwords.txt` is the offline list of common passwords a staff member cannot choose
(admin foundation story 13-3, DEC-C6). One entry per line, compared case-folded; lines that start
with `#` and blank lines are skipped. Entries shorter than 12 characters are never needed because
the length rule rejects them first.

`breached_passwords.txt` is the breached-password list: the entries of at least 12 characters of the
NCSC top 100k most used passwords as published in SecLists, one per line, case-insensitive
duplicates removed. Source: https://github.com/danielmiessler/SecLists/blob/master/Passwords/Common-Credentials/100k-most-used-passwords-NCSC.txt
(file of 835,538 bytes, 99,840 lines, fetched 2026-12-15; this slice has 1,197 entries). Licence: the
repository's MIT licence (Copyright (c) 2018 Daniel Miessler); the repository states no separate
origin or licence for this file. The loader reads both files. The data stays in the repository so
that no password is sent to an external service (NFR-01). The file is data only: nothing in it is
run.

`common_passwords.txt` is a small hand-kept starter set.

Blank passwords, one character or a short unit repeated, and straight keyboard, number or
alphabet runs are refused by rule (`app/modules/auth/domain/rules/password_shapes.py`), so the
list need not hold them. The loader reads a UTF-8 file of any size; a larger breached corpus can
replace this file without a code change.

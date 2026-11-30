# Auth seed

`common_passwords.txt` is the offline list of common passwords a staff member cannot choose
(admin foundation story 13-3, DEC-C6). One entry per line, compared case-folded; lines that start
with `#` and blank lines are skipped. Entries shorter than 12 characters are never needed because
the length rule rejects them first.

The bundled list is a small starter set. Before the first deployment replace or extend it with a
vetted public list of breached passwords (for example the most common entries of a published
corpus); the data stays in the repository so that no password is sent to an external service
(NFR-01).

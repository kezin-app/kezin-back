# Legal document seed

First versions (`1.0`, effective 2026-11-01 00:00 Asia/Almaty, no re-consent) of the eight legal
document types, loaded unchanged by the `legal_documents_seed_first_versions` Alembic revision.
Data model: `contracts/data-model/legal_documents.md`; decisions D-E6-2, D-E6-4, Q-E6-1.

## Files

`<document_type>.<language>.md` for the 8 types of `LegalDocumentType` and the languages `kk`,
`ru`, `en`. Kazakh and Russian are authoritative; English is a courtesy translation.

A file is, in order: an optional first line `<!-- PLACEHOLDER -->`, a front matter block between
two `---` lines with the keys `title` (at most 200 characters) and `summary`, and the Markdown
body (full text). All three must be non-empty.

## Placeholders

The files in this folder are development placeholders (Q-E6-1): the marker on the first line says
so. Counsel supplies the real texts and removes the marker. `make seed-check` accepts markers;
`python -m tool.seed.validate_legal_seed --production` rejects them and must pass before a release.

## Check

`make seed-check` (offline) lists problems and prints the counts.

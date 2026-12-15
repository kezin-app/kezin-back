# Reports seed

`reply_templates.json`: version-1 reply templates (D-E10-5), one per purpose and outcome, with `title`
and `body` in ru, kk and en. `{case_number}` is the only placeholder. The wording needs founder or legal
approval before launch (Q-E10-2). Loaded by migration `0033_reports_reply_seed`; validated by
`make seed-check`.

`stop_words.json`: the starter stop-word list of rule P19 (BRQ-04 R11) in ru, kk and en, with common
Latin spellings of Russian. `clear` blocks publication; `ambiguous` sends the text to review and also
refuses a display name. `reason` says why a term is ambiguous and is not loaded. Terms are written in
their normalized form (lower case, `е` for `ё`, single spaces) and matched as whole words, so each
inflected form is its own entry. The founder reviews the list and a native speaker checks the Kazakh
and Russian before it ships. Loaded by migration `0044_reports_stop_word_seed`, which keeps any term
staff already entered; validated by `make seed-check`. Staff change the list in Web Admin afterwards.

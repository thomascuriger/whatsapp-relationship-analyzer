# data/ — private, git-ignored

Everything in this folder except this README is ignored by git.

Suggested layout:

```
data/
  raw/        backups as copied from the phones (msgstore.db.crypt15, key file,
              iOS backup folder, "Export chat" .txt/.zip files, contacts .vcf)
  exports/    output of Whatsapp-Chat-Exporter (result.json + media)
  wara.db     normalized analysis database created by `wara import`
  aliases.json  optional: merge/rename persons (see README)
  demo/       generated demo data (`wara demo`)
```

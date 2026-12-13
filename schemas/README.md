# TWB schemas

`twb_2026.1.0.xsd` and `twb_2026.2.0.xsd` come from
[tableau/tableau-document-schemas](https://github.com/tableau/tableau-document-schemas) (Apache-2.0, see
`LICENSE-tableau-document-schemas.txt`). The only change is a `schemaLocation` on the two bare
`xs:import`s, pointing at the local stubs `user.xsd` and `xml.xsd`, so `xmllint` can compile them offline.

Used by `scripts/twb_tool.py xsd`. To add a release, copy `schemas/<YYYY_R>/twb_<YYYY.R>.0.xsd` and apply
the same two-line patch.

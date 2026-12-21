# About this build

This documentation was built on **2026-12-21 09:50 UTC** from commit 739b09f on branch master, for **lag 0.0.5** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.5) is behind the latest release on PyPI (0.0.6): `pip install lag` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 739b09fa5f2230c0d21aa51c18926358a424838b |
| Branch              | master                                   |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/thorwhalen/lag        |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | thorwhalen/lag                                                                |
| Run          | 50773630934                                                                   |
| Ref          | refs/heads/master                                                             |
| Event commit | 739b09fa5f2230c0d21aa51c18926358a424838b (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                                         |
|---------------|-----------------------------------------|
| theme         | auto (Sphinx theme pydata_sphinx_theme) |
| accent        | #90314e                                 |
| api_generator | autosummary                             |
| ignore        | tests/, scrap/, examples/               |
| agent_outputs | true                                    |
| aggregates    | md                                      |
| ai_artifacts  | true                                    |

## Package on PyPI

Latest release: 0.0.6, newer than the documented version (0.0.5).

## Reproduce

```bash
git clone https://github.com/thorwhalen/lag && cd lag
git checkout 739b09fa5f2230c0d21aa51c18926358a424838b
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).

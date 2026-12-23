# About this build

This documentation was built on **2026-12-23 11:13 UTC** from commit 9dd50a4 on branch master, for **lag 0.0.8** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.8) is behind the latest release on PyPI (0.0.9): `pip install lag` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 9dd50a4c2a73d2d791f917fdb3d6f00f48eaffbe |
| Branch              | master                                   |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/thorwhalen/lag        |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | thorwhalen/lag                                                                |
| Run          | 51317767961                                                                   |
| Ref          | refs/heads/master                                                             |
| Event commit | 9dd50a4c2a73d2d791f917fdb3d6f00f48eaffbe (in the history of the built commit) |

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

Latest release: 0.0.9, newer than the documented version (0.0.8).

## Reproduce

```bash
git clone https://github.com/thorwhalen/lag && cd lag
git checkout 9dd50a4c2a73d2d791f917fdb3d6f00f48eaffbe
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).

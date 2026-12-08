# Third-party and Data Notices

## Project license

The project is licensed under the MIT License, as authorized by the maintainer. See `LICENSE` for the full text. Third-party projects, models, dependencies, and source content remain subject to their own licenses and terms.

## External projects and models

The following assets are used through their existing local installations and are not copied into this repository:

- **FinCUGE**: existing Qwen3-0.6B base model and three LoRA adapters, invoked through the original single-GPU HTTP service. No model weights are redistributed.
- **EFDW**: existing enterprise financial data warehouse, accessed only through documented read-only APIs.
- **MinerU**: existing independent Python environment and offline academic index, invoked through a separate subprocess.
- **BAAI/bge-small-zh-v1.5**: used by the existing MinerU environment for the FinSight CPU news index. Model files are not redistributed.

Users must review the licenses and usage terms of these projects and models when installing them separately.

## News and document content

- RSS sources currently configured are the National Bureau of Statistics of China and China News Service.
- AKShare `stock_news_em` is an optional experimental collector for Eastmoney aggregated stock-news records. AKShare is open-source software, but this does not make upstream news content open-licensed or grant redistribution rights. Original publisher fields and source URLs are preserved; the collector is not represented as an official Eastmoney API.
- Content is stored as feed-provided excerpts or necessary excerpts with source URLs and collection metadata.
- `excerpt_only` does not imply permission for full-text redistribution, commercial use, or redistribution of source databases.
- MinerU academic documents are research references, not company announcements or independent proof of company events.

Real news databases, uploaded documents, evaluation labels, model outputs, and local research materials are not included in the repository.

## Software dependencies

Python and JavaScript dependencies are pinned in `requirements.txt`, `requirements-dev.txt`, and `web/package-lock.json`. Their packages remain subject to their own licenses.

A community-built Windows pgvector binary was used only for local verification and was not redistributed. Production use requires an independent review of build provenance, licensing, upgrade policy, and software supply-chain security. The local PostgreSQL `trust` configuration is restricted to loopback and must not be exposed publicly.

## Acceptance boundaries

- Successful inference does not establish model accuracy.
- Sentiment is not a stock-price or business-performance prediction.
- Similar news does not automatically establish the same event or independent verification.
- No investment advice is provided.

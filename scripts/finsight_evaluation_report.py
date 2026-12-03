import json

from app.config import settings
from app.finsight.evaluation_service import FinSightEvaluationService
from app.finsight.evaluation_store import EvaluationRepository
from app.finsight.store import SQLiteFinSightStore


def main():
    service = FinSightEvaluationService(
        SQLiteFinSightStore(settings.finsight_db_path),
        EvaluationRepository(settings.data_dir / "evaluation.db"),
    )
    print(json.dumps(service.metrics().model_dump(mode="json"), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

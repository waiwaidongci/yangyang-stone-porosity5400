"""Translate CSV observations into the same strict contract used by JSON imports."""
import csv
import io

from src.domain.contract import Observation
from src.errors import Problem
from src.schemas.datasets import DatasetInput


def parse_cell(raw, field):
    kind = Observation.model_fields[field].annotation
    if kind is str:
        return raw
    return kind(raw)


def read_upload(name, content):
    reference = Observation.model_fields
    try:
        decoded = content.decode("utf-8-sig")
        records = csv.DictReader(io.StringIO(decoded, newline=""), strict=True)
        headers = records.fieldnames
        if headers is None or len(headers) != len(reference) or set(headers) != set(reference):
            raise ValueError("CSV columns must match the observation schema.")
        rows = []
        for line, row in enumerate(records, 2):
            if len(rows) >= 5000:
                raise ValueError("CSV exceeds 5000 observations.")
            if None in row or any(cell is None for cell in row.values()):
                raise ValueError(f"CSV line {line} has the wrong number of columns.")
            try:
                values = {field: parse_cell(cell, field) for field, cell in row.items()}
                rows.append(Observation.model_validate(values))
            except ValueError as error:
                raise ValueError(f"Invalid observation at CSV line {line}.") from error
        return DatasetInput(name=name, rows=rows)
    except (ValueError, csv.Error) as error:
        raise Problem(422, "invalid_csv", str(error)) from None

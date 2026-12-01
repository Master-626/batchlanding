import csv
from datetime import date
import io
import itertools
import json
import unittest

from batchlanding.contracts import ContractError, HeaderError, bind_header, compile_contract, convert_row


def spec():
    return {
        "id_column": "account_id",
        "columns": [
            {"name": "account_id", "type": "text"},
            {"name": "quantity", "type": "integer"},
            {"name": "day", "type": "date_iso", "nullable": False},
            {"name": "memo", "type": "text"},
        ],
    }


class ContractChecks(unittest.TestCase):
    def setUp(self):
        self.spec = spec()
        self.contract = compile_contract(self.spec)
        self.header = [c.name for c in self.contract.columns]
        self.bound = bind_header(self.contract, self.header)

    def test_every_permutation_produces_same_typed_row_and_column_order(self):
        fields = {"account_id": "００0007", "quantity": "+08", "day": "2024-02-29", "memo": " x "}
        expected = {"account_id": "００0007", "quantity": 8, "day": date(2024, 2, 29), "memo": " x "}
        for header in itertools.permutations(self.header):
            bound = bind_header(self.contract, header)
            result, errors = convert_row(bound, [fields[col] for col in header])
            self.assertEqual((result, errors), (expected, []))
            self.assertEqual(list(result), self.header)

    def test_replay_json_spec_and_resolve_csv_logical_records(self):
        raw = 'day,memo,quantity,account_id\r\n2024-01-31,"note,\nline",0,00001\r\n'
        for config in (self.spec, json.loads(json.dumps(self.spec))):
            reader = csv.reader(io.StringIO(raw, newline=""), strict=True)
            bound = bind_header(compile_contract(config), next(reader))
            self.assertEqual([convert_row(bound, line) for line in reader], [
                ({"account_id": "00001", "quantity": 0, "day": date(2024, 1, 31), "memo": "note,\nline"}, [])
            ])

    def test_contract_input_is_not_linked_by_reference(self):
        self.spec["columns"][0]["name"] = "changed"
        self.assertEqual(self.contract.columns[0].name, "account_id")
        self.assertEqual(compile_contract(spec()), self.contract)

    def test_bad_header_never_creates_partial_binding_or_echoes_unknown_data(self):
        for header, missing, extra, dup in [
            ([], 4, 0, 0),
            (["day", "day", "memo", "account_id"], 1, 0, 1),
            (["account_id", "quantity", "day", "memo", "SECRET_COLUMN"], 0, 1, 0),
            (["account_id", "quantity", "Day", "memo"], 1, 1, 0),
            (["account_id", "SECRET_COLUMN", "SECRET_COLUMN", "memo"], 2, 1, 1),
        ]:
            with self.subTest(header=header), self.assertRaises(HeaderError) as caught:
                bind_header(self.contract, header)
            err = caught.exception
            self.assertEqual((len(err.missing), err.unexpected, err.duplicates), (missing, extra, dup))
            self.assertNotIn("SECRET_COLUMN", str(err))
            self.assertNotIn("SECRET_COLUMN", repr(vars(err)))

    def test_invalid_values_report_each_field_without_leaking_values_or_valid_fields(self):
        bound = bind_header(self.contract, ["memo", "quantity", "day", "account_id"])
        row, errors = convert_row(bound, ["SECRET_NOTE", "SECRET_NUMBER", "SECRET_DATE", "SECRET_ID"])
        self.assertIsNone(row)
        self.assertEqual(errors, [{"field": "quantity", "reason": "invalid_integer"},
                                  {"field": "day", "reason": "invalid_date_iso"}])
        self.assertNotIn("SECRET_", json.dumps(errors))

    def test_nulls_empty_only_and_id_always_required(self):
        self.assertEqual(convert_row(self.bound, ["000", "", "2000-01-01", ""]),
                         ({"account_id": "000", "quantity": None, "day": date(2000, 1, 1), "memo": None}, []))
        self.assertEqual(convert_row(self.bound, ["", " ", "", "NULL"]), (None, [
            {"field": "account_id", "reason": "required"}, {"field": "quantity", "reason": "invalid_integer"},
            {"field": "day", "reason": "required"}]))
        self.assertEqual(convert_row(self.bound, [" 00 ", "-0", "2000-01-01", "NULL"])[0]["memo"], "NULL")
        self.assertEqual(convert_row(self.bound, [" 00 ", "-0", "2000-01-01", " "])[0]["account_id"], " 00 ")

    def test_width_or_non_string_fields_never_raise_or_emit_values(self):
        for record in (["SECRET"], self.header + ["SECRET"], "bare string", None):
            self.assertEqual(convert_row(self.bound, record), (None, [{"field": None, "reason": "row_width"}]))
        self.assertEqual(convert_row(self.bound, ["id", None, "2024-01-01", ""]), (None, [
            {"field": "quantity", "reason": "not_text_input"}
        ]))

    def test_int64_boundaries_decimal_only_and_no_unbounded_int_conversion(self):
        for raw, val in [("-9223372036854775808", -(2**63)), ("9223372036854775807", 2**63-1),
                         ("+"+"0"*6000+"01", 1), ("-"+"0"*6000, 0)]:
            self.assertEqual(convert_row(self.bound, ["01", raw, "2024-01-01", ""])[0]["quantity"], val)
        for raw in ("9223372036854775808", "-9223372036854775809", "9"*6000):
            self.assertEqual(convert_row(self.bound, ["01", raw, "2024-01-01", ""])[1][0]["reason"],
                             "integer_out_of_range")
        for raw in ("1.0", "01e3", " 12", "1_000", "１２", "1,000", "+"):
            self.assertEqual(convert_row(self.bound, ["01", raw, "2024-01-01", ""])[1][0]["reason"],
                             "invalid_integer")

    def test_dates_reject_noncanonical_spelling_and_invalid_days(self):
        for raw in ("0000-01-01", "1900-02-29", "2023-02-29", "2024-2-29", "20240229",
                    "2024-W01-1", "2024-01-01T00:00:00", "٢٠٢٤-٠٢-٢٩"):
            self.assertEqual(convert_row(self.bound, ["01", "+1", raw, ""])[1],
                             [{"field": "day", "reason": "invalid_date_iso"}])
        self.assertEqual(convert_row(self.bound, ["01", "0", "2000-02-29", ""])[1], [])

    def test_bad_contracts_fail_closed(self):
        variants = [
            {**spec(), "id_column": "no such field"}, {**spec(), "autodetect": True},
            {**spec(), "columns": []}, {**spec(), "columns": spec()["columns"]*2},
        ]
        for field in [
            {"name": "account_id", "type": "integer"}, {"name": "account_id", "type": "text", "nullable": True},
            {"name": "account_id", "type": "text", "nullable": 0}, {"name": "", "type": "text"},
            {"name": "account_id", "type": "guess"}, {"name": "account_id", "type": "text", "trim": True}
        ]:
            variants.append({**spec(), "columns": [field]})
        for variant in variants:
            with self.subTest(variant=variant), self.assertRaises(ContractError):
                compile_contract(variant)


if __name__ == "__main__":
    unittest.main()

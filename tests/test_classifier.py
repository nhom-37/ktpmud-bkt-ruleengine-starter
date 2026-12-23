import io
import json
import unittest
from datetime import datetime, timedelta
from uuid import UUID
from contextlib import redirect_stderr

from rule_engine.classifier import classify


CASE = {
    "tuoi": 25,
    "huyet_ap_tam_thu": 120,
    "huyet_ap_tam_thu_nen": 150,
    "co_di_nguyen_nghi_ngo": False,
    "co_ton_thuong_da_niem_mac": True,
    "co_trieu_chung_ho_hap": True,
    "co_trieu_chung_tuan_hoan": False,
    "co_trieu_chung_tieu_hoa_nang": False,
    "di_nguyen_qua_duong_hit": False,
}


class ClassifierTests(unittest.TestCase):
    def assert_case(self, case, level, rule_id, reason=None):
        audit = io.StringIO()
        with redirect_stderr(audit):
            result = classify(case)
        self.assertEqual(set(result), {"muc_do", "rule_id", "ly_do"})
        self.assertEqual((result["muc_do"], result["rule_id"]), (level, rule_id))
        if reason:
            self.assertIn(reason, result["ly_do"])
        if rule_id:
            self.assertIn(rule_id, result["ly_do"])
        lines = audit.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        record = json.loads(lines[0])
        self.assertEqual(set(record), {"Timestamp", "User_UUID", "Action_Type", "Status"})
        self.assertEqual(record["Status"], level)
        self.assertEqual(record["Action_Type"], "CLASSIFY")
        self.assertEqual(UUID(record["User_UUID"]).version, 4)
        self.assertEqual(datetime.fromisoformat(record["Timestamp"]).utcoffset(), timedelta(0))
        self.assertNotIn("synthetic", lines[0])
        self.assertNotIn("synthetic", result["ly_do"])
        return record

    def test_rules_and_priority(self):
        self.assert_case(CASE, "PHAN_VE", "R01-PV")
        both = dict(CASE, co_di_nguyen_nghi_ngo=True)
        self.assert_case(both, "PHAN_VE", "R02-PV")
        r03 = dict(both, co_ton_thuong_da_niem_mac=False)
        self.assert_case(r03, "PHAN_VE", "R03-PV")
        inhaled = dict(r03, di_nguyen_qua_duong_hit=True)
        self.assert_case(inhaled, "THEO_DOI", None)
        self.assert_case(dict(inhaled, co_trieu_chung_tuan_hoan=True,
                              co_trieu_chung_ho_hap=False), "PHAN_VE", "R03-PV")
        self.assert_case(dict(both, huyet_ap_tam_thu=89), "SOC_PHAN_VE", "R-SOC")

    def test_boundaries(self):
        for age, pressure, baseline, shock in (
            (0.5, 69, None, True), (0.5, 70, None, False), (1, 71, None, True),
            (10.5, 90, None, True), (10.5, 91, None, False),
            (17.99, 89, None, True), (17.99, 90, None, False),
            (18, 89, 100, True), (18, 90, 100, False), (25, 106, 150, False),
            (0.99, 69, None, True), (0.99, 70, None, False), (1, 70, None, True),
            (1, 72, None, False), (10.99, 90, None, True), (11, 90, None, False),
            (11, 89, None, True), (17.99, 100, 150, False), (18, 100, 150, True),
            (25, 104, 150, True), (25, 105, 150, False),
        ):
            with self.subTest(age=age, pressure=pressure):
                case = dict(CASE, tuoi=age, huyet_ap_tam_thu=pressure,
                            huyet_ap_tam_thu_nen=baseline)
                self.assert_case(case, "SOC_PHAN_VE" if shock else "PHAN_VE",
                                 "R-SOC" if shock else "R01-PV")

    def test_missing_values(self):
        for field, level, rule_id in (
            ("tuoi", "THEO_DOI", None),
            ("co_di_nguyen_nghi_ngo", "THEO_DOI", None),
            ("co_trieu_chung_tuan_hoan", "PHAN_VE", "R01-PV"),
            ("huyet_ap_tam_thu", "PHAN_VE", "R01-PV"),
            ("huyet_ap_tam_thu_nen", "PHAN_VE", "R01-PV"),
        ):
            with self.subTest(field=field):
                self.assert_case(dict(CASE, **{field: None}), level, rule_id)
                self.assert_case({key: value for key, value in CASE.items() if key != field},
                                 level, rule_id)
        self.assert_case(dict(CASE, huyet_ap_tam_thu=89, huyet_ap_tam_thu_nen=None),
                         "SOC_PHAN_VE", "R-SOC")

    def test_invalid_values_and_audit_session(self):
        session = self.assert_case(CASE, "PHAN_VE", "R01-PV")["User_UUID"]
        for case in (
            dict(CASE, tuoi=True), dict(CASE, tuoi=float("nan")), dict(CASE, tuoi=-1),
            dict(CASE, huyet_ap_tam_thu="80"), dict(CASE, huyet_ap_tam_thu=-1),
            dict(CASE, co_trieu_chung_ho_hap="false"), dict(CASE, tuoi="25"),
            dict(CASE, co_trieu_chung_ho_hap=1), dict(CASE, huyet_ap_tam_thu=120.0),
            dict(CASE, co_trieu_chung_ho_hap="true"), dict(CASE, unknown="synthetic"),
        ):
            record = self.assert_case(case, "THEO_DOI", None, "Đầu vào không hợp lệ")
            self.assertEqual(record["User_UUID"], session)

    def test_plan_normal_and_missing_reasons(self):
        base = dict(CASE, co_ton_thuong_da_niem_mac=False, co_trieu_chung_ho_hap=False)
        self.assert_case(base, "THEO_DOI", None)
        self.assert_case(dict(base, huyet_ap_tam_thu=80), "THEO_DOI", None)
        self.assert_case(dict(CASE, co_trieu_chung_ho_hap=False,
                              co_trieu_chung_tuan_hoan=True), "PHAN_VE", "R01-PV")
        for data in (base, CASE):
            self.assert_case({k: v for k, v in data.items() if k != "tuoi"},
                             "THEO_DOI", None, "Thiếu tuổi")
        self.assert_case({k: v for k, v in CASE.items() if k != "co_trieu_chung_ho_hap"},
                         "THEO_DOI", None, "Chưa đủ dữ liệu")
        for data in (dict(CASE, huyet_ap_tam_thu=None),
                     {k: v for k, v in CASE.items() if k != "huyet_ap_tam_thu"}):
            self.assert_case(data, "PHAN_VE", "R01-PV", "Thiếu huyết áp")

    def test_r02_gastrointestinal_and_missing_baseline(self):
        data = dict(CASE, co_di_nguyen_nghi_ngo=True, co_trieu_chung_ho_hap=False,
                    co_trieu_chung_tieu_hoa_nang=True)
        self.assert_case(data, "PHAN_VE", "R02-PV")
        del data["huyet_ap_tam_thu_nen"]
        data["huyet_ap_tam_thu"] = 110
        for case in (data, dict(data, huyet_ap_tam_thu_nen=None),
                     dict(data, huyet_ap_tam_thu_nen=0)):
            self.assert_case(case, "PHAN_VE", "R02-PV", "huyết áp nền")
        self.assert_case(dict(data, huyet_ap_tam_thu=89), "SOC_PHAN_VE", "R-SOC", "R02-PV")

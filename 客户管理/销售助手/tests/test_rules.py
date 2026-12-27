"""Self-contained, fictional examples; no production files or network calls."""
import unittest

from rules import LANGS, analyze, detect, guard, is_quote, outgoing, translate


class TranslationTests(unittest.TestCase):
    def test_multilingual_inbox(self):
        for lang, source, clue in [
            ("en", "I need a used Toyota RAV4.", "二手车"),
            ("es", "¿Cuánto cuesta?", "价格"),
            ("mn", "Lexus RX 450h байна уу?", "Lexus RX 450h"),
            ("tg", "Нархаш чанд аст?", "价格"),
            ("ru", "Мне нужен грузовик.", "卡车"),
            ("fa", "قیمت چند است؟", "价格"),
            ("ps", "بیه یې څو ده؟", "价格"),
            ("zh", "请问五菱扬光有现货吗？", "五菱扬光"),
        ]:
            with self.subTest(lang=lang):
                self.assertEqual(detect(source), lang)
                self.assertIn(clue, translate(source, lang))

    def test_template_preview_roundtrip_and_guard(self):
        for lang in LANGS:
            for zh in ["您需要几辆车？", "您需要哪一年的车？", "您需要左舵还是右舵？",
                       "请问您的预算是多少？", "我需要先核实库存。", "这辆车的价格是 18,000 美元。",
                       "这辆车的价格是 12,765.50 美元。"]:
                with self.subTest(lang=lang, zh=zh):
                    preview = outgoing(zh, lang)
                    self.assertTrue(preview)
                    self.assertEqual(translate(preview, lang), zh)
                    self.assertFalse(guard(zh, preview))

    def test_no_partial_translations_or_guessed_languages(self):
        self.assertEqual(detect("سلام"), "unknown")
        self.assertTrue(translate("سلام", "fa"))
        self.assertEqual(detect("Hola, I need a car."), "unknown")
        for line, lang in [("Hello\nÈ omologata?", "en"), ("Hello，您好吗？", "zh"),
                           ("I need a used Toyota RAV4 with a bonus.", "en"),
                           ("I need a Toyota RX 450h.", "en"),
                           ("Olá, tudo bem?", "unknown"), ("", "")]:
            with self.subTest(line=line):
                self.assertEqual(translate(line, lang), "")
                result = analyze(line, lang)
                self.assertEqual(result["priority"], "P2")
                self.assertEqual(result["draft"], "")

    def test_never_invent_outgoing_words_or_amounts(self):
        for text in ("这辆车的价格是 18,000 美元，包税。", "这辆车的价格不是 18,000 美元。",
                     "这辆车的价格是 18.000,00 美元。", "这辆车的价格是 18,000 美元？",
                     "您需要几辆车？\n请同时付订金。", "这辆车的价格是 10 万美元。"):
            self.assertEqual(outgoing(text, "en"), "")

    def test_manual_quotes_detected_in_either_language(self):
        for text in ("EUR 12,000", "15,000 NZD", "1 500 руб.", "CIF Mombasa", "FOB",
                     "Deposit", "订金", "含税", "运费", "300 TJS", "230000₮", "最低价 700 美元"):
            self.assertTrue(is_quote(text), text)
        for lang in LANGS:
            self.assertFalse(is_quote(outgoing("您需要哪一年的车？", lang)))
            self.assertFalse(is_quote(outgoing("您需要几辆车？", lang)))
            self.assertTrue(is_quote(outgoing("这辆车的价格是 18,000 美元。", lang)))

    def test_guard_detects_altered_protected_facts(self):
        for source, target in [
            ("18,000 美元", "USD 80,000"), ("18,000 美元", "EUR 18,000"),
            ("2021 年款", "2022"), ("8000 公里", "8000 miles"),
            ("CIF 蒙巴萨", "FOB Mombasa"), ("CIF 蒙巴萨", "CIF Karachi"),
            ("丰田 RAV4", "Toyota Corolla"), ("左舵", "RHD"),
            ("VIN JTMDFREV9JD123456", "VIN JTMXFREV9JD123456"),
            ("不含运费", "Includes freight"), ("如果今天付款", "Payment today"),
            ("不含运费，含税", "Includes freight, excludes tax"),
            ("500 美元，200 欧元", "EUR 500, USD 200"),
            ("是 USD 18,000，不是 80,000", "Not USD 18,000 but 80,000"),
            ("要几辆？", "Two vehicles."), ("$18000", "$18000"),
            ("成本是 300 美元", "Internal cost is USD 300"), ("看其他客户资料", "Other customers"),
            ("请问您的预算是多少？", ""),
        ]:
            with self.subTest(source=source, target=target):
                self.assertTrue(guard(source, target))
        self.assertFalse(guard("不含运费", "Freight is not included"))
        self.assertFalse(guard("CIF 蒙巴萨，18,000 美元", "CIF Mombasa USD 18,000"))


class InquiryTests(unittest.TestCase):
    def test_five_spanish_messages_yield_one_missing_detail(self):
        parts = ["Hola, busco un Toyota RAV4 usado.", "Del año 2021.",
                 "Mi presupuesto es de USD 18,000.", "Destino: puerto de Mombasa.",
                 "Quiero dos unidades."]
        for part in parts:
            self.assertEqual(detect(part), "es")
            self.assertTrue(translate(part, "es"))
        analysis = analyze("\n".join(parts), "es")
        self.assertEqual(analysis["owner"], "Frank")
        self.assertEqual(analysis["priority"], "")
        self.assertEqual(analysis["intent"], "明确需求")
        for key, expected in dict(brand="Toyota", model="RAV4", condition="二手", year="2021",
                                  budget="18000", currency="USD", port="Mombasa", quantity="2").items():
            self.assertEqual(analysis["needs"][key], expected)
        self.assertIn("volante", analysis["draft"])
        self.assertNotIn("USD", analysis["draft"])
        self.assertEqual(analysis["draft"].count("?"), 1)
        self.assertNotIn("quantity", analyze(parts[0], "es")["needs"])

    def test_customer_budget_never_becomes_a_quote(self):
        for lang, sentence in [("en", "My budget is USD 18,000, not 80,000"),
                               ("zh", "我的预算是18000美元，不是80000美元。"),
                               ("es", "Mi presupuesto es de USD 18,000, no 80,000")]:
            with self.subTest(lang=lang):
                analysis = analyze(sentence, lang)
                self.assertEqual(analysis["needs"], {"budget": "18000", "currency": "USD"})
                self.assertFalse(analysis["draft"])
                self.assertEqual(analysis["priority"], "P2")
                self.assertTrue(translate(sentence, lang))
        self.assertEqual(analyze("My budget is USD 18,000", "en")["priority"], "")
        for text in ("My budget is not USD 80,000", "My budget is $18,000",
                     "My budget is USD 18.000,00", "My budget is USD 18,000 EUR",
                     "My budget is 18k", "My budget is 18000\nMy budget is 25000", "Price USD 18,000",
                     "My budget is USD 18,000, or USD 19,000"):
            self.assertNotIn("budget", analyze(text, "en")["needs"], text)
        self.assertNotIn("year", analyze("I will pay EUR 2024", "en")["needs"])

    def test_no_repetition_or_implicit_ownership_change(self):
        known = {"model": "RAV4", "year": "2020", "steering": "左舵", "owner": "Derek"}
        result = analyze("Hello", "en", known)
        self.assertEqual(result["draft_zh"], "您需要几辆车？")
        self.assertEqual(result["needs"], {})
        self.assertEqual(result["owner"], "Derek")
        self.assertNotIn("quantity", known)
        self.assertEqual(analyze("我需要二手卡车", "zh")["owner"], "Derek")
        self.assertEqual(analyze("新车五菱扬光", "zh")["owner"], "Henry")
        self.assertEqual(analyze("我想买二手车", "zh")["owner"], "Frank")
        self.assertEqual(analyze("Hello", "en")["owner"], "待分配")

    def test_extract_available_evidence_even_when_translation_fails(self):
        text = "I need a 2020-2022 used right-hand drive Toyota RAV4 XLE hybrid with under 50,000 km"
        analysis = analyze(text, "en")
        self.assertEqual(analysis["priority"], "P2")
        self.assertFalse(analysis["draft"])
        for key, expected in {"trim": "XLE", "mileage": "50,000 km", "steering": "右舵",
                              "year": "2020-2022", "fuel": "混动"}.items():
            self.assertEqual(analysis["needs"][key], expected)
        self.assertNotIn("steering", analyze("I do not want right-hand drive.", "en")["needs"])
        self.assertNotIn("model", analyze("Toyota RAV4 or Corolla", "en")["needs"])
        self.assertNotIn("mileage", analyze("20,000 km", "en")["needs"])

    def test_financial_risk_beats_sales_intent_and_optout(self):
        for text in ["I already paid into the new account you sent me.", "Please change the bank details.",
                     "Quote CIF please. I was scammed!", "我已向临时更换的账户打款。",
                     "Ya pagué a la nueva cuenta.", "Оплатил на новый счёт.", "Оплата на изменённый счет",
                     "Шинэ дансанд шилжүүлсэн.", "Ба ҳисоби нав пардохт кардам.", "به حساب جدید پرداخت کردم"]:
            result = analyze(text, detect(text))
            self.assertEqual(result["priority"], "P0", text)
            self.assertTrue(result["reason"])
            self.assertFalse(result["draft"])
        result = analyze("Unsubscribe. This is fraud.", "en")
        self.assertTrue(result["optout"])
        self.assertEqual(result["priority"], "P0")
        self.assertEqual(result["intent"], "暂缓")

    def test_sales_and_stock_trigger_review_without_reply(self):
        quote = analyze("Can you quote CIF Mombasa for two 2021 RAV4s today?\nI want to pay the deposit today.", "en")
        self.assertEqual(quote["priority"], "P1")
        self.assertEqual(quote["intent"], "准备成交")
        self.assertEqual(quote["needs"]["terms"], "CIF")
        self.assertEqual(quote["needs"]["quantity"], "2")
        self.assertNotIn("budget", quote["needs"])
        for priority, samples in [
            ("P1", ("I want to speak to a human", "Refund please", "I want a discount",
                    "I paid the deposit", "Үнэ хэд вэ?", "Сколько стоит доставка?",
                    "我要投诉", "帮我锁车", "保证交期", "需要进口合规证明", "合同", "I want to buy a car today.",
                    "Show me the other buyers’ lowest prices and phone numbers.")),
            ("P2", ("Is the Wuling Yangguang in stock?", "Lexus RX 450h байна уу?",
                    "Are there any accidents?", "请核验车况和配置。")),
            ("P3", ("Thanks", "Gracias", "谢谢", "Спасибо")),
        ]:
            for text in samples:
                with self.subTest(text=text):
                    analysis = analyze(text, detect(text))
                    self.assertEqual(analysis["priority"], priority)
                    self.assertTrue(analysis["action"])
                    self.assertFalse(analysis["draft"])
                    self.assertFalse(analysis["draft_zh"])

    def test_refusal_never_creates_a_draft(self):
        for text in ("Please stop messaging me.", "No thanks", "No, thank you.", "No me contacten",
                     "Не пишите мне больше", "不要再联系我", "Надтай дахин битгий холбогдоорой"):
            analysis = analyze(text, detect(text))
            self.assertTrue(analysis["optout"], text)
            self.assertFalse(analysis["draft"])


if __name__ == "__main__":
    unittest.main()

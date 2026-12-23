import os
import unittest
from unittest.mock import patch

from env_config_guard import Field, load_config, redact


class ConfigTests(unittest.TestCase):
    def test_loads_only_declared_keys(self):
        schema = dict(HOST=Field(), PORT=Field(int), RATE=Field(float),
                      DEBUG=Field(bool), TAGS=Field(list))
        values = dict(HOST=" localhost ", PORT="8000", RATE="0.5", DEBUG=" No ",
                      TAGS="one, two,, ", OTHER="ignored")
        self.assertEqual(load_config(schema, values), dict(
            HOST=" localhost ", PORT=8000, RATE=0.5, DEBUG=False, TAGS=["one", "two"]
        ))

    def test_boolean_spellings(self):
        for raw in ("TRUE", " yes ", "1", "On", "false", "NO", "0", "off"):
            with self.subTest(raw=raw):
                expected = raw in ("TRUE", " yes ", "1", "On")
                self.assertIs(load_config({"X": Field(bool)}, {"X": raw})["X"], expected)

    def test_reports_every_problem_without_echoing_input(self):
        schema = dict(HOST=Field(), PORT=Field(int), DEBUG=Field(bool), RATE=Field(float))
        with self.assertRaises(ValueError) as caught:
            load_config(schema, dict(PORT="invalid", DEBUG="maybe", RATE="bad"))
        self.assertEqual(str(caught.exception),
                         "HOST: missing required variable; PORT: expected int; "
                         "DEBUG: expected bool; RATE: expected float")
        self.assertIsNone(caught.exception.__context__)

    @patch.dict(os.environ, {"PORT": "9090"}, clear=True)
    def test_defaults_are_parsed_only_for_absent_optional_keys(self):
        schema = dict(PORT=Field(int, required=False, default="80"),
                      NOTE=Field(required=False))
        self.assertEqual(load_config(schema), {"PORT": 9090})
        self.assertEqual(load_config(schema, {}), {"PORT": 80})
        with self.assertRaisesRegex(ValueError, "PORT"):
            load_config(schema, {"PORT": ""})

    def test_bad_schema(self):
        with self.assertRaises(ValueError):
            Field(int, default="1")
        with self.assertRaises(TypeError):
            Field(dict)
        with self.assertRaises(TypeError):
            Field(int, required=False, default=1)

    def test_redaction_does_not_change_input(self):
        names = ["ACCESS_TOKEN", "clientSecret", "db_password", "ApiKey", "PIN"]
        schema = {key: Field() for key in names}
        schema["PIN"] = Field(secret=True)
        schema["HOST"] = Field()
        values = dict.fromkeys(names, "example")
        values.update(HOST="localhost", UNKNOWN="extra")
        before = values.copy()
        masked = redact(values, schema)
        self.assertEqual(masked, {**dict.fromkeys(names, "***"), "HOST": "localhost",
                                  "UNKNOWN": "***"})
        self.assertEqual(values, before)
        self.assertIsNot(masked, values)

    def test_secret_defaults_stay_out_of_repr_and_errors(self):
        spec = Field(int, required=False, default="example", secret=True)
        self.assertNotIn("example", repr(spec))
        with self.assertRaises(ValueError) as caught:
            load_config({"PIN": spec}, {})
        self.assertEqual(str(caught.exception), "PIN: expected int")

    def test_inclusive_bounds_and_parsed_defaults(self):
        schema = dict(PORT=Field(int, min_value=0, max_value=80),
                      RATE=Field(float, required=False, default="0.5", min_value=0.5))
        for port in ("0", "80"):
            self.assertEqual(load_config(schema, dict(PORT=port)),
                             dict(PORT=int(port), RATE=0.5))

    def test_constraints_join_other_errors_without_exposing_values(self):
        schema = dict(PORT=Field(int, min_value=1),
                      RATE=Field(float, required=False, default="2.5", max_value=2),
                      PIN=Field(secret=True, choices=["private"]), HOST=Field(),
                      SIZE=Field(int, max_value=10))
        with self.assertRaises(ValueError) as caught:
            load_config(schema, dict(PORT="0", PIN="wrong", SIZE="invalid"))
        self.assertEqual(str(caught.exception),
                         "PORT: below minimum; RATE: above maximum; "
                         "PIN: not an allowed choice; HOST: missing required variable; "
                         "SIZE: expected int")
        self.assertNotIn("private", repr(schema))

    def test_choices_are_exact_and_independent_of_input_list(self):
        options = ["dev", "prod"]
        schema = dict(MODE=Field(choices=options), NOTE=Field(required=False, choices=[""]))
        options.clear()
        self.assertEqual(load_config(schema, dict(MODE="dev")), dict(MODE="dev"))
        for value in ("Dev", "dev ", ""):
            with self.assertRaisesRegex(ValueError, "MODE"):
                load_config(schema, dict(MODE=value))

    def test_nonfinite_values_on_bounded_fields(self):
        for value in ("nan", "inf", "-inf"):
            with self.assertRaisesRegex(ValueError, "finite"):
                load_config(dict(X=Field(float, min_value=0)), dict(X=value))
        self.assertEqual(load_config(dict(X=Field(float)), dict(X="inf"))["X"], float("inf"))

    def test_invalid_constraints(self):
        for kind, options in [(bool, dict(min_value=1)), (int, dict(max_value=True)),
                              (int, dict(choices=["1"])), (str, dict(choices="prod")),
                              (str, dict(choices=["dev", 1]))]:
            with self.subTest(options=options), self.assertRaises(TypeError):
                Field(kind, **options)
        with self.assertRaises(ValueError):
            Field(int, min_value=2, max_value=1)
        with self.assertRaises(ValueError):
            Field(float, min_value=float("nan"))
        with self.assertRaises(ValueError):
            Field(choices=[])

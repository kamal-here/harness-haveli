# Test lies

A test lies when it passes whatever the code does. Check each test against these five.

| Lie | How to spot it | Fix |
|---|---|---|
| tautological assert | The expected value is computed by calling the code under test, or the assert compares a value with itself or is always true. A round trip of two inverse functions (decode of encode) is not this lie. | Assert a literal value worked out by hand. |
| test that reads the source | It opens the source file of the code under test and matches text, instead of calling the code. A test whose subject is a text file (a skill, a config, a generated file) may read it. | Call the public interface and assert on the result. |
| over-stubbed test that cannot fail | Every collaborator is a stub, so the assert only checks the stub's canned answer: change the stub's answer or break the code and the test still passes. A stubbed clock or network edge around real logic is fine. | Stub only the slow or outside edge and run the real logic. |
| focused or skipped test without a reason | A focus marker (`.only`, `fit`, `fdescribe`) anywhere, or an unconditional skip (`.skip`, `xit`, `@unittest.skip`, `pytest.mark.skip`) with no reason text. A skip with a reason, or `skipIf` or `skipUnless` with a reason, is not this lie. | Remove the focus, then run or delete the test. A skip keeps a reason. |
| assert on structure instead of behaviour | It checks that a method was called, or the shape of an object, and not what the user gets. A call or a shape that is itself the result (a message sent, a JSON contract) is behaviour. | Assert the output or the visible effect. |

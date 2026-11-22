# Test lies

A test lies when it passes whatever the code does. Check each test against these five.

| Lie | How to spot it | Fix |
|---|---|---|
| Tautological assert | The expected value is computed with the code under test, or the assert compares a value with itself or is always true. | Assert a literal value worked out by hand. |
| Test that reads the source | It opens the source file and matches text, instead of calling the code. | Call the public interface and assert on the result. |
| Over-stubbed test that cannot fail | Every collaborator is a stub, so the assert only checks the stub's canned answer. | Stub only the slow or outside edge and run the real logic. |
| Focused or skipped test without a reason | `only`, `fit`, `skip`, `xit` or `@unittest.skip` with no reason text. | Remove the focus, then run or delete the test. A skip keeps a reason. |
| Assert on structure instead of behaviour | It checks that a method was called, or the shape of an object, and not what the user gets. | Assert the output or the visible effect. |

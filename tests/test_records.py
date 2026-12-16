import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.records import RecordError, iter_records, read_documents


class RecordStreamTests(unittest.TestCase):
    def test_record_without_attrs(self):
        items = list(iter_records('{"type":"ATTR","ticket":36,"id":"e544"}|||\n'))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].record["id"], "e544")
        self.assertEqual(items[0].attrs, {})

    def test_record_with_attrs(self):
        line = '{"type":"LINE","ticket":486,"id":"x"}||{"lineGroup":"g","startX":1}|\n'
        items = list(iter_records(line))
        self.assertEqual(items[0].attrs["lineGroup"], "g")
        self.assertEqual(items[0].attrs["startX"], 1)

    def test_blank_lines_are_skipped(self):
        items = list(iter_records('\n\n{"type":"META"}|||\n'))
        self.assertEqual(len(items), 1)

    def test_invalid_json_raises_with_line_number(self):
        with self.assertRaises(RecordError) as ctx:
            list(iter_records('{"type":"META"}|||\n{broken\n'))
        self.assertIn("line 2", str(ctx.exception))

    def test_trailing_garbage_raises(self):
        with self.assertRaises(RecordError):
            list(iter_records('{"type":"META"}||| trailing\n'))

    def test_documents_split_on_dochead(self):
        stream = "\n".join(
            [
                '{"type":"DOCHEAD","ticket":1}||{"docType":"SYMBOL","uuid":"s1"}|',
                '{"type":"META","ticket":2,"id":"META"}||{"title":"sym"}|',
                '{"type":"DOCHEAD","ticket":3}||{"docType":"SCH_PAGE","uuid":"p1"}|',
                '{"type":"COMPONENT","ticket":4,"id":"c1"}||{"x":1,"y":2}|',
            ]
        )
        path = Path(self._tmpdir()) / "sample.esch2"
        path.write_text(stream, encoding="utf-8")
        docs = read_documents(path)
        self.assertEqual([d.doc_type for d in docs], ["SYMBOL", "SCH_PAGE"])
        self.assertEqual(len(docs[0].items), 1)
        self.assertEqual(docs[1].uuid, "p1")
        self.assertEqual(docs[1].items[0].record["id"], "c1")

    @staticmethod
    def _tmpdir():
        import tempfile

        return tempfile.mkdtemp(prefix="bdrc_test_")


if __name__ == "__main__":
    unittest.main()

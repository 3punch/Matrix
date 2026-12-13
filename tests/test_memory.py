import tempfile
import unittest
from pathlib import Path

from agents.memory import MemoryKind, MemoryStore, MemoryWeights, lexical_similarity


class MemoryStoreTests(unittest.TestCase):
    def test_sqlite_persists_and_isolates_agents(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "memories.sqlite3"
            with MemoryStore(path) as store:
                aria = store.add("aria", MemoryKind.OBSERVATION, "آریا با سارا دربارهٔ پروژه صحبت کرد", tick=3,
                                 day=1, time="08:45", importance=8, tags=("conversation", "sara"))
                store.add("sara", "plan", "پیدا کردن هم‌تیمی", tick=2, importance=5)
            with MemoryStore(path) as reopened:
                self.assertEqual(reopened.get(aria.id), aria)
                self.assertEqual([item.agent_id for item in reopened.list("aria")], ["aria"])
                self.assertEqual(reopened.recent("sara")[0].kind, MemoryKind.PLAN)
                self.assertEqual(reopened.recent("missing"), [])

    def test_weighted_retrieval_recency_importance_and_persian_similarity(self):
        with MemoryStore() as store:
            old = store.add("aria", "observation", "گفت‌وگو دربارهٔ پروژه گروهی", tick=1, importance=5)
            recent = store.add("aria", "observation", "غذا خوردن در کافه", tick=20, importance=3)
            important = store.add("aria", "reflection", "امتحان ریاضی", tick=10, importance=10)
            result = store.retrieve("aria", "پروژهٔ گروهی", current_tick=20, limit=1,
                                    weights=MemoryWeights(recency=0, importance=0, similarity=1))
            self.assertEqual(result[0].id, old.id)
            result = store.retrieve("aria", current_tick=20, limit=1,
                                    weights=MemoryWeights(recency=1, importance=0, similarity=0))
            self.assertEqual(result[0].id, recent.id)
            half_life = store.add("aria", "observation", "نیمه عمر", tick=0, importance=0)
            result = store.retrieve("aria", current_tick=24, limit=10,
                                    weights=MemoryWeights(recency=1, importance=0, similarity=0))
            self.assertEqual(next(item.score for item in result if item.id == half_life.id), 0.5)
            result = store.retrieve("aria", current_tick=20, limit=1,
                                    weights=MemoryWeights(recency=0, importance=1, similarity=0))
            self.assertEqual(result[0].id, important.id)
            self.assertGreater(lexical_similarity("پروژه گروهی", "پروژهٔ گروهی"), 0.9)

    def test_optional_embeddings_and_top_k(self):
        with MemoryStore() as store:
            first = store.add("aria", "observation", "اول", tick=1, embedding=(1, 0))
            store.add("aria", "observation", "دوم", tick=2, embedding=(0, 1))
            result = store.retrieve("aria", current_tick=2, top_k=1, query_embedding=(1, 0),
                                    weights=MemoryWeights(recency=0, importance=0, similarity=1))
            self.assertEqual(result[0].id, first.id)
            self.assertEqual(result[0].score, 1.0)
            store.set_embedding(first.id, (0, 1))
            self.assertEqual(store.get(first.id).embedding, (0.0, 1.0))
            self.assertEqual(store.search("aria", limit=0), [])

    def test_daily_plans_and_sessions(self):
        with MemoryStore() as store:
            store.add("aria", "plan", "روز اول", tick=1, day=1, session_id="one")
            store.add("aria", "plan", "روز دوم", tick=97, day=2, session_id="one")
            store.add("aria", "plan", "جلسه دیگر", tick=2, day=1, session_id="two")
            self.assertEqual(len(store.plans_for_day("aria", 1)), 2)
            self.assertEqual(len(store.plans_for_day("aria", 1, session_id="one")), 1)
            self.assertEqual(len(store.retrieve("aria", session_id="two")), 1)

    def test_invalid_values_are_rejected(self):
        with MemoryStore() as store:
            with self.assertRaises(ValueError):
                store.add("", "observation", "متن", tick=1)
            with self.assertRaises(ValueError):
                store.add("aria", "observation", "متن", tick=-1)
            with self.assertRaises(ValueError):
                store.add("aria", "observation", "متن", tick=1, importance=11)
            with self.assertRaises(ValueError):
                store.add("aria", "invalid", "متن", tick=1)
            with self.assertRaises(ValueError):
                store.add("aria", "observation", "متن", tick=1, embedding=(float("nan"),))
        with self.assertRaises(ValueError):
            MemoryWeights(recency=0, importance=0, similarity=0)


if __name__ == "__main__":
    unittest.main()

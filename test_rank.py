import unittest
import numpy as np
from rank import rerank,author_score
class MockModel:
    def encode(self,texts,normalize_embeddings=True):
        return np.array([[1.,0.] if "halo" in t else [0.,1.] for t in texts])
def paper(i,t,author="A Scientist"):
    return dict(id=i,title=t,abstract=t,authors=[author],topic_score=8,novelty_score=8,usefulness_score=8)
class RankingTests(unittest.TestCase):
    def test_cold_start(self):
        p=paper("1","halo")
        self.assertAlmostEqual(rerank({"papers":[p]},[],{},[])["papers"][0]["score"],7.4)
    def test_follow(self):
        self.assertGreater(author_score(paper("1","halo"),[],[],{"a scientist"}),5)
    def test_embeddings(self):
        p=[paper("1","halo"),paper("2","star")]
        r=rerank({"papers":p},[paper("3","halo")],{"3":1},[],MockModel())
        self.assertEqual(r["papers"][0]["id"],"1")
if __name__=="__main__":unittest.main()

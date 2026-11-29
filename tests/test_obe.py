from backend.obe import student_clo, course_clo, plo

def test_weighted_clo():
    assert student_clo([{"earned":8,"available":10,"weight":2},{"earned":4,"available":10,"weight":1}]) == 100*20/30

def test_course_and_plo():
    assert course_clo([80,50,60]) == 100*2/3
    assert plo([(80,2),(50,1)]) == 70

def test_empty():
    assert student_clo([]) is None

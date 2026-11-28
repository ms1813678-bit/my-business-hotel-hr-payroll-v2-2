from decimal import Decimal
from types import SimpleNamespace
import pytest
from app.leave_termination_decision import basis_for

def test_other_employee_basis_is_refused():
    item=SimpleNamespace(employee_id=22,employee_code_snapshot='SYN-OTHER',salary_basis=Decimal('3000'),performance_bonus=Decimal('600'))
    db=SimpleNamespace(get=lambda *a,**k:item)
    with pytest.raises(ValueError):basis_for(db,SimpleNamespace(id=11,code='SYN-OWNER'),1)

def test_changed_employee_code_is_refused():
    item=SimpleNamespace(employee_id=11,employee_code_snapshot='SYN-OLD',salary_basis=Decimal('3000'),performance_bonus=Decimal('600'))
    db=SimpleNamespace(get=lambda *a,**k:item)
    with pytest.raises(ValueError):basis_for(db,SimpleNamespace(id=11,code='SYN-NEW'),1)

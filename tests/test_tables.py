import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from receipts.models import Product


@pytest.mark.parametrize(("price_baisa", "stock"), [(0, 1), (-500, 1), (500, -1)])
def test_database_rejects_impossible_products(engine, price_baisa, stock):
    with pytest.raises(IntegrityError), Session(engine) as session, session.begin():
        session.add(Product(sku="X-1", name="Thing", price_baisa=price_baisa, stock=stock))

from functools import lru_cache


@lru_cache
def price(quantity):
    return quantity * 12


def checkout():
    return price(3) + price(3)


if __name__ == '__main__':
    print(checkout())

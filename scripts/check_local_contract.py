#!/usr/bin/env python3
"""Check the shared contract and the C arrays used by codec tests."""
import check_login_contract
from gen_vectors import check_generated


def main():
    check_login_contract.main()
    check_generated()


if __name__ == "__main__":
    main()

"""Toy generator: the single source of truth for the example's reported number."""
share = 54.8
open("share.md", "w").write(f"mechanically checkable: {share}%\n")

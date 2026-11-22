"""
Tests for things in the McUtils packages
"""

def run_tests():
    import os, sys
    test_dir = os.path.dirname(os.path.abspath(__file__))
    root, pkg = os.path.split(test_dir)

    sys.path.pop(0)
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(test_dir))))

    from Peeves.TestUtils import TestManager
    from Peeves.ci.TestContexts import register_test_contexts
    register_test_contexts(TestManager)

    # provide a nice way to automatically pipe print output to stderr so it appears in the regular
    # output area for the unit tests
    TestManager.run(test_root=root, test_pkg=pkg, cmd_line=True)

if __name__ == '__main__':
    run_tests()
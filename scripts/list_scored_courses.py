"""
List the courses that need a grade refresh after deploying "score only when auto-graded".

Run inside the LMS (or Studio) Django shell. It is read-only. It prints, for every
course holding an interactive_content_xblock block in a graded subsection, how many
such blocks it has and how many of them have auto-grading on, then one line with the
course ids ready to paste into the management commands in README.rst ("Upgrading").

    ./manage.py lms shell -c "exec(open('/path/to/list_scored_courses.py').read())"

Only courses with such a block need the refresh. Block structures and persisted
grades of every other course are unaffected by the change.
"""
from xmodule.modulestore import ModuleStoreEnum
from xmodule.modulestore.django import modulestore

BLOCK_TYPE = 'interactive_content_xblock'


def _graded_subsection(store, item):
    """The graded sequential holding ``item``, or None."""
    location = item.location
    while location is not None:
        location = store.get_parent_location(location)
        if location is None:
            return None
        if location.block_type == 'sequential':
            sequential = store.get_item(location)
            return sequential if getattr(sequential, 'graded', False) else None
    return None


def affected_courses():
    """Yield (course_key, graded_blocks, auto_graded_blocks) for each course to refresh."""
    store = modulestore()
    for summary in store.get_course_summaries():
        key = summary.id
        with store.branch_setting(ModuleStoreEnum.Branch.published_only, key):
            items = store.get_items(key, qualifiers={'category': BLOCK_TYPE})
            graded = [item for item in items if _graded_subsection(store, item)]
        if graded:
            yield key, len(graded), sum(1 for item in graded if item.auto_grade_enabled)


def main():
    """Print the report."""
    found = list(affected_courses())
    for key, graded, auto_graded in found:
        print(f'{key}\t{graded} block(s) in graded subsections, {auto_graded} auto-graded')
    print()
    print(f'{len(found)} course(s). Course ids for the commands:')
    print(' '.join(str(key) for key, _, _ in found))


main()

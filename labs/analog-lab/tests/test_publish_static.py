import os
import time

from remelec_lab.publish_static import publish


def test_rollback_keeps_the_restored_build_when_deploying_again(tmp_path):
    static = tmp_path / "source"
    dest = tmp_path / "published"
    static.mkdir()
    dest.mkdir()
    asset = static / "app.css"
    builds = []
    for index, content in enumerate(("a", "b", "c")):
        asset.write_text(content)
        builds.append(publish(dest, static))
        old_time = time.time() - 1000 + index
        os.utime(dest / builds[-1], (old_time, old_time))

    asset.write_text("a")
    assert publish(dest, static) == builds[0]
    asset.write_text("d")
    latest = publish(dest, static)

    assert {path.name for path in dest.iterdir()} == {latest, builds[0], builds[2]}

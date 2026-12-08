"""Add read-only authored camera matrices to the existing signed Unity readback."""

from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

from editor_transport_qa import ensure
import signed_original_post_observer as observer


OBSERVER_SHA256 = "b968c29739083c8a6d75c5db689c0b8cdce8eb1e42c070a2d25d9e55f4b25d86"
ANCHOR = 'return {main:row.role === "main", enabled:'
MATRICES = r'''return {main:row.role === "main",
            projection:row.role === "main" ? g(ctx,camera,"get_projectionMatrix",row.object,function (v) {
              return raw(ctx,v,16,"review.projection",9);
            }) : null,
            worldToCamera:row.role === "main" ? g(ctx,camera,"get_worldToCameraMatrix",row.object,function (v) {
              return raw(ctx,v,16,"review.worldToCamera",9);
            }) : null,
            enabled:'''


@contextmanager
def observe(device, worker, apk, toolkit, executable):
    source = Path(observer.__file__).read_bytes()
    ensure(sha256(source).hexdigest() == OBSERVER_SHA256 and observer.AGENT.count(ANCHOR) == 1,
           "The exact existing signed read-only camera observer changed")
    original = observer.AGENT
    observer.AGENT = original.replace(ANCHOR, MATRICES, 1)
    try:
        with observer.observe(device, worker, apk, toolkit, executable) as read:
            yield read
    finally:
        observer.AGENT = original

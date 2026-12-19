"""Version 2 pixel evidence. Normalized boxes use the displayed image orientation."""

from collections import defaultdict

import cv2
import numpy as np
from PIL import Image


def thumbnail(image, limit):
    image = image.convert("RGB")
    image.thumbnail((limit, limit), Image.Resampling.LANCZOS)
    return np.asarray(image)


def normalized_box(left, top, right, bottom, width, height):
    return [
        round(v, 4)
        for v in (left / width, top / height, right / width, bottom / height)
    ]


def copy_signal(image):
    gray = cv2.cvtColor(thumbnail(image, 960), cv2.COLOR_RGB2GRAY)
    height, width = gray.shape
    keypoints, desc = cv2.ORB_create(nfeatures=1600, fastThreshold=10).detectAndCompute(
        gray, None
    )
    if desc is None or len(desc) < 12:
        return []
    points = np.rint([p.pt for p in keypoints]).astype(int)
    pairs = defaultdict(set)
    for neighbors in cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(desc, desc, k=8):
        i = neighbors[0].queryIdx
        far = [
            m for m in neighbors if np.linalg.norm(points[m.trainIdx] - points[i]) >= 32
        ]
        if (
            len(far) < 2
            or far[0].distance > 36
            or far[0].distance >= 0.78 * far[1].distance
        ):
            continue
        a, b = sorted((tuple(points[i]), tuple(points[far[0].trainIdx])))
        dx, dy = b[0] - a[0], b[1] - a[1]
        pairs[round(dx / 4), round(dy / 4)].add((a, b))

    for group in sorted(pairs.values(), key=len, reverse=True):
        if len(group) < 6:
            break
        matches = []
        for a, b in sorted(group):
            blocks = [gray[y - 5 : y + 6, x - 5 : x + 6] for x, y in (a, b)]
            if min(block.std() for block in blocks) < 6:
                continue
            if cv2.matchTemplate(*blocks, cv2.TM_CCOEFF_NORMED)[0, 0] >= 0.92:
                matches.append((a, b))
        if len(matches) < 6:
            continue
        boxes = []
        for cluster in zip(*matches):
            low, high = np.min(cluster, axis=0), np.max(cluster, axis=0)
            if min(high - low) < 20:
                break
            boxes.append(normalized_box(*(low - 5), *(high + 6), width, height))
        if len(boxes) == 2:
            return [
                dict(
                    kind="copy",
                    box=boxes[0],
                    reference_box=boxes[1],
                    matches=len(matches),
                )
            ]
    return []


def transient_signal(before, current, after):
    """Find a spatially concentrated excursion bracketed by a stable scene."""
    if before.shape != current.shape or after.shape != current.shape:
        return []

    def changed(a, b):
        return cv2.absdiff(a, b).max(axis=2) > 24

    background_change = changed(before, after)
    if background_change.mean() > 0.01:
        return []
    mask = changed(current, before) & changed(current, after) & ~background_change
    if not 0.0015 <= mask.mean() <= 0.08:
        return []
    _, _, stats, _ = cv2.connectedComponentsWithStats(
        mask.astype("uint8"), connectivity=8
    )
    if len(stats) < 2:
        return []
    x, y, w, h, area = max(stats[1:], key=lambda entry: entry[cv2.CC_STAT_AREA])
    if area < mask.size * 0.0015:
        return []
    height, width = mask.shape
    return [
        dict(
            kind="transient",
            box=normalized_box(x, y, x + w, y + h, width, height),
            area_fraction=round(float(area / mask.size), 6),
        )
    ]

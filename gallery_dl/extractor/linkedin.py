# -*- coding: utf-8 -*-

# Copyright 2015-2025 Mike Fährmann
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License version 2 as
# published by the Free Software Foundation.

"""Extractors for https://www.linkedin.com/"""

from .common import Extractor, Message
from .. import text, util
import json
import re
import html


class LinkedinExtractor(Extractor):
    """Base class for linkedin extractors"""

    category = "linkedin"
    directory_fmt = ("{category}", "{username}")
    filename_fmt = "{post_id}_{title}.{extension}"
    archive_fmt = "{post_id}"
    root = "https://www.linkedin.com"
    useragent = util.USERAGENT_FIREFOX
    referer = True

    def __init__(self, match):
        Extractor.__init__(self, match)
        # Handle different URL patterns
        if len(match.groups()) >= 2:
            self.post_id = match.group(2)  # Second group is the post ID
            self.username = match.group(1)
        else:
            # For video URLs with only post ID
            self.post_id = match.group(1)
            self.username = "linkedin_user"

    def _extract_video_data(self, page):
        """Extract video sources from page"""
        video_sources = []

        # Method 1: Look for video element with data-sources attribute
        video_pattern = re.compile(
            r'<video[^>]*data-sources="([^"]+)"[^>]*>', re.DOTALL
        )
        match = video_pattern.search(page)
        if match:
            try:
                # Decode HTML entities
                sources_json = html.unescape(match.group(1))
                video_sources = json.loads(sources_json)
                if video_sources:
                    self.log.debug(
                        f"Found {len(video_sources)} video sources via data-sources"
                    )
                    return video_sources
            except json.JSONDecodeError:
                self.log.debug("Failed to parse video sources JSON from data-sources")

        # Method 2: Look for embedded JSON data with video information
        json_patterns = [
            r"window\.__INITIAL_DATA__\s*=\s*({.+?});",
            r'"videoPlayback":\s*({.+?})',
            r'"streamingMedia":\s*({.+?})',
            r'"progressiveUrl":\s*"([^"]+)"',
        ]

        for pattern in json_patterns:
            matches = re.findall(pattern, page, re.DOTALL)
            for match_data in matches:
                try:
                    # Decode HTML entities
                    decoded_data = (
                        html.unescape(match_data)
                        if isinstance(match_data, str)
                        else match_data
                    )

                    if pattern == json_patterns[3]:  # progressiveUrl pattern
                        video_sources.append({"src": decoded_data, "type": "video/mp4"})
                    else:
                        data = (
                            json.loads(decoded_data)
                            if isinstance(decoded_data, str)
                            else decoded_data
                        )
                        extracted = self._extract_video_from_json(data)
                        if extracted:
                            video_sources.extend(extracted)
                except (json.JSONDecodeError, KeyError):
                    continue

        # Method 3: Look for direct video URLs in page
        url_patterns = [
            r'https://[^"\']*\.mp4[^"\']*',
            r'https://media-exp.*\.licdn\.com[^"\']*video[^"\']*',
        ]

        for pattern in url_patterns:
            matches = re.findall(pattern, page)
            for url in matches:
                # Decode HTML entities in URLs
                decoded_url = html.unescape(url)
                if not any(vs.get("src") == decoded_url for vs in video_sources):
                    video_sources.append({"src": decoded_url, "type": "video/mp4"})

        if video_sources:
            self.log.debug(
                f"Found {len(video_sources)} video sources via alternative methods"
            )

        return video_sources

    def _extract_video_from_json(self, data):
        """Extract video URLs from JSON data structures"""
        videos = []

        if isinstance(data, dict):
            # Look for common video URL patterns in the JSON
            video_keys = [
                "progressiveUrl",
                "streamingUrl",
                "url",
                "src",
                "progressiveUrl",
                "hlsUrl",
                "dashUrl",
            ]

            for key in video_keys:
                if key in data and data[key]:
                    video_url = data[key]
                    if isinstance(video_url, str) and video_url.startswith("http"):
                        videos.append(
                            {
                                "src": video_url,
                                "type": "video/mp4",
                                "width": data.get("width", 0),
                                "height": data.get("height", 0),
                                "bitrate": data.get("bitrate", 0),
                            }
                        )

            # Handle nested structures
            for value in data.values():
                if isinstance(value, (dict, list)):
                    nested_videos = self._extract_video_from_json(value)
                    videos.extend(nested_videos)

        elif isinstance(data, list):
            for item in data:
                nested_videos = self._extract_video_from_json(item)
                videos.extend(nested_videos)

        return videos

    def _extract_metadata(self, page):
        """Extract metadata from the page"""
        metadata = {}

        # Extract title
        title_match = re.search(r"<title[^>]*>([^<]+)</title>", page)
        if title_match:
            title = title_match.group(1)
            # Remove LinkedIn suffixes
            title = re.sub(r"\s*\|\s*[^|]+$", "", title)
            metadata["title"] = title.strip()

        # Extract description
        desc_match = re.search(
            r'<meta[^>]*name=["\']description["\'][^>]*content=["\']([^"\']+)["\']',
            page,
        )
        if desc_match:
            metadata["description"] = desc_match.group(1)

        # Extract date
        date_match = re.search(
            r'<meta[^>]*property=["\']article:published_time["\'][^>]*content=["\']([^"\']+)["\']',
            page,
        )
        if date_match:
            metadata["date"] = date_match.group(1)

        # Also try to extract from JSON-LD structured data
        jsonld_match = re.search(
            r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>([^<]+)</script>',
            page,
        )
        if jsonld_match:
            try:
                jsonld_data = json.loads(jsonld_match.group(1))
                if isinstance(jsonld_data, dict):
                    if "headline" in jsonld_data and not metadata.get("title"):
                        metadata["title"] = jsonld_data["headline"]
                    if "description" in jsonld_data and not metadata.get("description"):
                        metadata["description"] = jsonld_data["description"]
                    if "uploadDate" in jsonld_data and not metadata.get("date"):
                        metadata["date"] = jsonld_data["uploadDate"]
                    if "creator" in jsonld_data:
                        creator = jsonld_data["creator"]
                        if isinstance(creator, dict) and "name" in creator:
                            metadata["creator"] = creator["name"]
            except json.JSONDecodeError:
                self.log.debug("Failed to parse JSON-LD metadata")

        return metadata


class LinkedinPostExtractor(LinkedinExtractor):
    """Extractor for LinkedIn posts"""

    subcategory = "post"
    pattern = r"(?:https?://)?(?:www\.)?linkedin\.com/posts/([^/]+)_.*-([0-9]+)"
    example = "https://www.linkedin.com/posts/username_activity-1234567890-AbCd"

    def items(self):
        # Add custom headers to mimic browser
        self.session.headers.update(
            {
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
                "Accept-Language": "en-US,en;q=0.9",
                "Accept-Encoding": "gzip, deflate, br",
                "DNT": "1",
                "Connection": "keep-alive",
                "Upgrade-Insecure-Requests": "1",
                "Sec-Fetch-Dest": "document",
                "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Site": "none",
                "Sec-Fetch-User": "?1",
                "Sec-Ch-Ua": '"Google Chrome";v="119", "Chromium";v="119", "Not?A_Brand";v="24"',
                "Sec-Ch-Ua-Mobile": "?0",
                "Sec-Ch-Ua-Platform": '"macOS"',
                "Cache-Control": "max-age=0",
            }
        )

        page_response = self.request(self.url)
        page = page_response.text

        # Store cookies for video requests
        self.cookies = page_response.cookies

        # Extract video data from the page
        video_data = self._extract_video_data(page)
        if not video_data:
            self.log.warning("No video content found")
            return

        # Check if authentication might be required
        self.log.info(
            "Found %d video source(s). Note: LinkedIn videos may require authentication.",
            len(video_data),
        )
        self.log.info(
            "If downloads fail with 403 errors, try: gallery-dl --cookies cookies.txt <URL>"
        )

        # Extract metadata
        metadata = self._extract_metadata(page)

        # Process each video source
        for video in video_data:
            video_url = video.get("src")
            if not video_url:
                continue

            video_data = {
                "url": video_url,
                "post_id": self.post_id,
                "username": self.username,
                "title": metadata.get("title", ""),
                "description": metadata.get("description", ""),
                "date": metadata.get("date", ""),
                "width": video.get("width", 0),
                "height": video.get("height", 0),
                "bitrate": video.get("data-bitrate", 0),
                "type": video.get("type", ""),
            }

            # Set filename from URL
            text.nameext_from_url(video_url, video_data)

            yield Message.Directory, "", video_data

            # Add custom headers for LinkedIn CDN
            video_data["_http_headers"] = {
                "Referer": self.url,
                "Origin": "https://www.linkedin.com",
                "Accept": "*/*",
                "Accept-Language": "en-US,en;q=0.9",
                "Accept-Encoding": "gzip, deflate, br",
                "Connection": "keep-alive",
                "Sec-Fetch-Dest": "empty",
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Site": "same-site",
                "User-Agent": self.session.headers.get(
                    "User-Agent", util.USERAGENT_FIREFOX
                ),
                "X-LinkedIn-Version": "2.0.0",
                "X-Requested-With": "XMLHttpRequest",
                "X-Li-Track": '{"clientVersion":"1.0.*"}',
                "csrf-token": self.cookies.get("JSESSIONID", ""),
                "li-at": self.cookies.get("li_at", ""),
            }

            yield Message.Url, video_url, video_data


class LinkedinVideoExtractor(LinkedinExtractor):
    """Extractor for LinkedIn videos from feed updates"""

    subcategory = "video"
    pattern = (
        r"(?:https?://)?(?:www\.)?linkedin\.com/feed/update/urn:li:activity:([0-9]+)"
    )
    example = "https://www.linkedin.com/feed/update/urn:li:activity:1234567890"

    def items(self):
        # Add custom headers to mimic browser
        self.session.headers.update(
            {
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
                "Accept-Language": "en-US,en;q=0.9",
                "Accept-Encoding": "gzip, deflate, br",
                "DNT": "1",
                "Connection": "keep-alive",
                "Upgrade-Insecure-Requests": "1",
                "Sec-Fetch-Dest": "document",
                "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Site": "none",
                "Sec-Fetch-User": "?1",
                "Sec-Ch-Ua": '"Google Chrome";v="119", "Chromium";v="119", "Not?A_Brand";v="24"',
                "Sec-Ch-Ua-Mobile": "?0",
                "Sec-Ch-Ua-Platform": '"macOS"',
                "Cache-Control": "max-age=0",
            }
        )

        page_response = self.request(self.url)
        page = page_response.text

        # Store cookies for video requests
        self.cookies = page_response.cookies

        # Extract video data from the page
        video_data = self._extract_video_data(page)
        if not video_data:
            self.log.warning("No video content found in feed update")
            return

        # Check if authentication might be required
        self.log.info(
            "Found %d video source(s). Note: LinkedIn videos may require authentication.",
            len(video_data),
        )
        self.log.info(
            "If downloads fail with 403 errors, try: gallery-dl --cookies cookies.txt <URL>"
        )

        # Extract metadata
        metadata = self._extract_metadata(page)
        metadata["post_id"] = self.post_id

        # Process each video source
        for video in video_data:
            video_url = video.get("src")
            if not video_url:
                continue

            video_info = {
                "url": video_url,
                "post_id": self.post_id,
                "title": metadata.get("title", f"LinkedIn Video {self.post_id}"),
                "description": metadata.get("description", ""),
                "date": metadata.get("date", ""),
                "width": video.get("width", 0),
                "height": video.get("height", 0),
                "bitrate": video.get("bitrate", 0),
                "type": video.get("type", ""),
            }

            # Set filename from URL
            text.nameext_from_url(video_url, video_info)

            yield Message.Directory, "", video_info

            # Add custom headers for LinkedIn CDN
            video_info["_http_headers"] = {
                "Referer": self.url,
                "Origin": "https://www.linkedin.com",
                "Accept": "*/*",
                "Accept-Language": "en-US,en;q=0.9",
                "Accept-Encoding": "gzip, deflate, br",
                "Connection": "keep-alive",
                "Sec-Fetch-Dest": "empty",
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Site": "same-site",
                "User-Agent": self.session.headers.get(
                    "User-Agent", util.USERAGENT_FIREFOX
                ),
                "X-LinkedIn-Version": "2.0.0",
                "X-Requested-With": "XMLHttpRequest",
                "X-Li-Track": '{"clientVersion":"1.0.*"}',
                "csrf-token": self.cookies.get("JSESSIONID", ""),
                "li-at": self.cookies.get("li_at", ""),
            }

            yield Message.Url, video_url, video_info

"""Summarize EEM pcapng Ethernet/IP/UDP frames without printing raw payloads."""
import argparse
import collections
import datetime
import hashlib
import json
import socket
from pathlib import Path

import dpkt

parser = argparse.ArgumentParser()
parser.add_argument('capture', type=Path)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
counts = collections.Counter()
flows = collections.Counter()
udp_records = []
unique = set()
first = last = None
with args.capture.open('rb') as stream:
    reader = dpkt.pcapng.Reader(stream)
    assert reader.datalink() == dpkt.pcap.DLT_EN10MB, 'Expected Ethernet capture from phone EEM component'
    for timestamp, packet in reader:
        counts['captured_frames'] += 1
        unique.add(hashlib.sha256(packet).digest())
        first = timestamp if first is None else first
        last = timestamp
        try:
            frame = dpkt.ethernet.Ethernet(packet)
            network = frame.data
            if isinstance(network, dpkt.ip.IP):
                family, kind = socket.AF_INET, 'IPv4'
            elif isinstance(network, dpkt.ip6.IP6):
                family, kind = socket.AF_INET6, 'IPv6'
            else:
                counts['ARP' if isinstance(network, dpkt.arp.ARP) else 'other_ethernet'] += 1
                continue
            counts[kind] += 1
            if not isinstance(network.data, dpkt.udp.UDP):
                counts['non_UDP'] += 1
                continue
            counts['UDP'] += 1
            udp = network.data
            source, destination = socket.inet_ntop(family, network.src), socket.inet_ntop(family, network.dst)
            flows[source, udp.sport, destination, udp.dport] += 1
            if udp.sport == 50005 or udp.dport == 50005:
                counts['debug_port_50005_frames'] += 1
                udp_records.append(dict(time_utc=datetime.datetime.fromtimestamp(timestamp, datetime.timezone.utc).isoformat(),
                                        source=source, source_port=udp.sport, destination=destination,
                                        destination_port=udp.dport, payload_bytes=len(udp.data),
                                        payload_prefix4=udp.data[:4].hex(), payload_sha256=hashlib.sha256(udp.data).hexdigest()))
        except (dpkt.UnpackError, ValueError, IndexError) as error:
            counts['undecodable_frames'] += 1
            counts[type(error).__name__] += 1
result = dict(capture_sha256=hashlib.sha256(args.capture.read_bytes()).hexdigest(),
              capture_size=args.capture.stat().st_size, unique_frame_count=len(unique), counts=dict(counts),
              first_time_utc=None if first is None else datetime.datetime.fromtimestamp(first, datetime.timezone.utc).isoformat(),
              last_time_utc=None if last is None else datetime.datetime.fromtimestamp(last, datetime.timezone.utc).isoformat(),
              flows=[dict(source=s, source_port=sp, destination=d, destination_port=dp, frames=n)
                     for (s, sp, d, dp), n in flows.items()], debug_port_frames=udp_records,
              limit='UDP port 50005 traffic is not proof of an authenticated KD connection or kernel initialization')
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
print(json.dumps({k: v for k, v in result.items() if k != 'debug_port_frames'}, indent=2))

#!/usr/bin/env python3
"""
Parse kernel migration request logs and calculate duration statistics.
"""

import sys
import re
from collections import defaultdict

def parse_migration_logs(log_file):
    """
    Parse kernel logs for migration request patterns.
    
    Pattern expected:
    [ TIMESTAMP ] Handling migration request for PID X, address ADDR with N pages in mode M
    [ TIMESTAMP ] Finished handling migration request for PID X, address ADDR with N pages in mode M, ret = R
    """
    
    # Regex patterns
    start_pattern = re.compile(
        r'\[\s*([\d.]+)\s*\]\s+Handling migration request for PID (\d+), '
        r'address ([0-9a-fA-F]+) with (\d+) pages in mode (\d+)'
    )
    
    end_pattern = re.compile(
        r'\[\s*([\d.]+)\s*\]\s+Finished handling migration request for PID (\d+), '
        r'address ([0-9a-fA-F]+) with (\d+) pages in mode (\d+), ret = (-?\d+)'
    )
    
    # Track pending and completed migrations
    # Key: (pid, address)
    pending = {}  
    completed = []
    incomplete = []
    
    with open(log_file, 'r') as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
                
            # Check for start of migration
            start_match = start_pattern.search(line)
            if start_match:
                timestamp = float(start_match.group(1))
                pid = int(start_match.group(2))
                address = start_match.group(3)
                pages = int(start_match.group(4))
                mode = int(start_match.group(5))
                
                key = (pid, address)
                if key in pending:
                    print(f"Warning: duplicate start for PID {pid}, address {address} at line {line_num}")
                
                pending[key] = {
                    'start_time': timestamp,
                    'pid': pid,
                    'address': address,
                    'pages': pages,
                    'mode': mode,
                    'start_line': line_num
                }
                continue
            
            # Check for end of migration
            end_match = end_pattern.search(line)
            if end_match:
                timestamp = float(end_match.group(1))
                pid = int(end_match.group(2))
                address = end_match.group(3)
                # pages and mode from end match (should match start)
                pages = int(end_match.group(4))
                mode = int(end_match.group(5))
                ret = int(end_match.group(6))
                
                key = (pid, address)
                if key not in pending:
                    print(f"Warning: orphaned end for PID {pid}, address {address} at line {line_num}")
                    continue
                
                start_info = pending.pop(key)
                duration = timestamp - start_info['start_time']
                
                completed.append({
                    'pid': pid,
                    'address': address,
                    'pages': pages,
                    'mode': mode,
                    'start_time': start_info['start_time'],
                    'end_time': timestamp,
                    'duration': duration,
                    'return_code': ret,
                    'start_line': start_info['start_line'],
                    'end_line': line_num
                })
    
    # Any remaining pending are incomplete
    incomplete = list(pending.values())
    
    return completed, incomplete


def calculate_statistics(migrations):
    """Calculate statistics for completed migrations."""
    if not migrations:
        return None
    
    durations = [m['duration'] for m in migrations]
    pages = [m['pages'] for m in migrations]
    
    n = len(durations)
    total_duration = sum(durations)
    
    # Mean
    mean_duration = total_duration / n
    
    # Min/Max
    min_duration = min(durations)
    max_duration = max(durations)
    
    # Standard deviation
    variance = sum((d - mean_duration) ** 2 for d in durations) / n
    std_dev = variance ** 0.5
    
    # Percentiles
    sorted_durations = sorted(durations)
    p50 = sorted_durations[n // 2] if n % 2 else (sorted_durations[n//2 - 1] + sorted_durations[n//2]) / 2
    p95 = sorted_durations[int(n * 0.95)] if n > 1 else sorted_durations[0]
    p99 = sorted_durations[int(n * 0.99)] if n > 1 else sorted_durations[0]
    
    return {
        'count': n,
        'total_duration': total_duration,
        'mean': mean_duration,
        'min': min_duration,
        'max': max_duration,
        'std_dev': std_dev,
        'p50': p50,
        'p95': p95,
        'p99': p99
    }


def print_results(completed, incomplete, stats):
    """Print formatted results."""
    print("=" * 80)
    print("MIGRATION REQUEST ANALYSIS")
    print("=" * 80)
    
    # Completed migrations detail
    print(f"\n--- Completed Migrations ({len(completed)}) ---")
    print(f"{'PID':>6} | {'Address':>16} | {'Pages':>6} | {'Mode':>4} | "
          f"{'Start Time':>12} | {'End Time':>12} | {'Duration (s)':>12} | {'Return':>6}")
    print("-" * 110)
    
    for m in sorted(completed, key=lambda x: x['start_time']):
        print(f"{m['pid']:>6} | {m['address']:>16} | {m['pages']:>6} | {m['mode']:>4} | "
              f"{m['start_time']:>12.6f} | {m['end_time']:>12.6f} | {m['duration']:>12.6f} | {m['return_code']:>6}")
    
    # Incomplete migrations
    if incomplete:
        print(f"\n--- Incomplete Migrations ({len(incomplete)}) ---")
        for m in incomplete:
            print(f"  PID {m['pid']}, address {m['address']}: started at {m['start_time']:.6f} "
                  f"(line {m['start_line']})")
    
    # Statistics
    if stats:
        print(f"\n--- Duration Statistics ---")
        print(f"  Count:           {stats['count']}")
        print(f"  Total time:      {stats['total_duration']:.6f} s ({stats['total_duration']*1000:.3f} ms)")
        print(f"  Mean:            {stats['mean']:.6f} s ({stats['mean']*1000:.3f} ms)")
        print(f"  Min:             {stats['min']:.6f} s ({stats['min']*1000:.3f} ms)")
        print(f"  Max:             {stats['max']:.6f} s ({stats['max']*1000:.3f} ms)")
        print(f"  Std Dev:         {stats['std_dev']:.6f} s ({stats['std_dev']*1000:.3f} ms)")
        print(f"  P50 (median):    {stats['p50']:.6f} s ({stats['p50']*1000:.3f} ms)")
        print(f"  P95:             {stats['p95']:.6f} s ({stats['p95']*1000:.3f} ms)")
        if stats['count'] >= 100:
            print(f"  P99:             {stats['p99']:.6f} s ({stats['p99']*1000:.3f} ms)")
        
        # Throughput
        total_pages = sum(m['pages'] for m in completed)
        total_time = stats['total_duration']
        print(f"\n--- Throughput ---")
        print(f"  Total pages:     {total_pages:,}")
        print(f"  Avg pages/mig:   {total_pages/stats['count']:.1f}")
        print(f"  Pages/second:    {total_pages/total_time:,.1f}")
        print(f"  Migrations/sec:  {stats['count']/total_time:.2f}")
        
        # Group by mode
        mode_groups = defaultdict(list)
        for m in completed:
            mode_groups[m['mode']].append(m['duration'])
        
        print(f"\n--- By Mode ---")
        for mode in sorted(mode_groups.keys()):
            durations = mode_groups[mode]
            mean = sum(durations) / len(durations)
            print(f"  Mode {mode}: {len(durations)} migrations, avg duration {mean*1000:.3f} ms")
    
    print("\n" + "=" * 80)


def main():
    if len(sys.argv) < 2:
        # Try to use stdin if no file provided
        import tempfile
        import os
        
        # Read from stdin and create temp file
        content = sys.stdin.read()
        if not content:
            print(f"Usage: {sys.argv[0]} <kernel.log>")
            print("       cat kernel.log | {argv[0]}")
            sys.exit(1)
        
        with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.log') as tmp:
            tmp.write(content)
            tmp_path = tmp.name
        
        try:
            completed, incomplete = parse_migration_logs(tmp_path)
        finally:
            os.unlink(tmp_path)
    else:
        log_file = sys.argv[1]
        try:
            completed, incomplete = parse_migration_logs(log_file)
        except FileNotFoundError:
            print(f"Error: File '{log_file}' not found")
            sys.exit(1)
        except Exception as e:
            print(f"Error parsing file: {e}")
            sys.exit(1)
    
    stats = calculate_statistics(completed)
    print_results(completed, incomplete, stats)


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""
Parse migration logs from FPGA/embedded system output.
Extracts durations from "Last migration took" lines and calculates statistics.
"""

import sys
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass
class MigrationRecord:
    """Represents a single migration measurement."""
    clock_cycles: int
    microseconds: float
    line_number: int
    context: str  # Surrounding context for debugging
    
    @property
    def milliseconds(self) -> float:
        return self.microseconds / 1000.0
    
    @property
    def seconds(self) -> float:
        return self.microseconds / 1000000.0


class MigrationLogParser:
    """Parser for FPGA/embedded migration logs."""
    
    # Pattern to match "Last migration took X clock cycles, which is Y us"
    MIGRATION_PATTERN = re.compile(
        r'Last migration took (\d+) clock cycles, which is ([\d.]+) us'
    )
    
    # Pattern to identify migration type from context
    HW_MIGRATION_PATTERN = re.compile(
        r'Requesting hardware migration of (\d+) pages for PID (\d+) to destination (\w+)'
    )
    REVERSE_MIGRATION_PATTERN = re.compile(
        r'Requesting reverse migration'
    )
    
    def __init__(self):
        self.records: List[MigrationRecord] = []
        self.pl_frequency: Optional[float] = None  # Hz
        self.errors: List[str] = []
    
    def parse_file(self, filepath: str) -> None:
        """Parse a log file."""
        with open(filepath, 'r') as f:
            self.parse_lines(f, filepath)
    
    def parse_stdin(self) -> None:
        """Parse from stdin."""
        self.parse_lines(sys.stdin, "<stdin>")
    
    def parse_lines(self, lines, source_name: str) -> None:
        """Parse lines from any iterable."""
        lines = list(lines)  # Convert to list to allow look-ahead/behind
        
        for i, raw_line in enumerate(lines, 1):
            line = raw_line.strip()
            
            # Extract PL frequency if present
            if 'PL frequency:' in line:
                match = re.search(r'PL frequency:\s*(\d+)', line)
                if match:
                    self.pl_frequency = int(match.group(1))
                continue
            
            # Parse migration duration
            match = self.MIGRATION_PATTERN.search(line)
            if not match:
                continue
            
            clock_cycles = int(match.group(1))
            microseconds = float(match.group(2))
            
            # Grab context (previous 3 and next 3 lines for type identification)
            context_start = max(0, i - 4)
            context_end = min(len(lines), i + 3)
            context = ''.join(lines[context_start:context_end])
            
            record = MigrationRecord(
                clock_cycles=clock_cycles,
                microseconds=microseconds,
                line_number=i,
                context=context
            )
            self.records.append(record)
    
    def classify_migration(self, record: MigrationRecord) -> str:
        """Classify migration type based on context."""
        context = record.context
        
        if self.REVERSE_MIGRATION_PATTERN.search(context):
            return "reverse"
        elif self.HW_MIGRATION_PATTERN.search(context):
            match = self.HW_MIGRATION_PATTERN.search(context)
            pages = match.group(1) if match else "?"
            pid = match.group(2) if match else "?"
            dest = match.group(3) if match else "?"
            return f"hw_to_{dest}"
        else:
            return "unknown"
    
    def calculate_stats(self, durations: List[float]) -> dict:
        """Calculate statistics for a list of durations (in microseconds)."""
        if not durations:
            return {}
        
        n = len(durations)
        total = sum(durations)
        mean = total / n
        
        sorted_durs = sorted(durations)
        median = sorted_durs[n // 2] if n % 2 else (sorted_durs[n//2 - 1] + sorted_durs[n//2]) / 2
        
        result = {
            'count': n,
            'total_us': total,
            'mean_us': mean,
            'mean_ms': mean / 1000,
            'mean_s': mean / 1000000,
            'min_us': min(durations),
            'max_us': max(durations),
            'median_us': median,
        }
        
        # Standard deviation
        if n > 1:
            variance = sum((d - mean) ** 2 for d in durations) / (n - 1)
            result['std_dev_us'] = variance ** 0.5
        else:
            result['std_dev_us'] = 0
        
        # Percentiles
        p95_idx = int(n * 0.95)
        p99_idx = int(n * 0.99)
        result['p95_us'] = sorted_durs[min(p95_idx, n-1)]
        result['p99_us'] = sorted_durs[min(p99_idx, n-1)]
        
        return result
    
    def analyze(self) -> dict:
        """Run full analysis on parsed records."""
        if not self.records:
            return {'error': 'No migration records found'}
        
        # Classify all records
        by_type = defaultdict(list)
        for record in self.records:
            mig_type = self.classify_migration(record)
            by_type[mig_type].append(record)
        
        results = {
            'total_records': len(self.records),
            'pl_frequency': self.pl_frequency,
            'overall': self._analyze_group(self.records),
            'by_type': {}
        }
        
        for mig_type, records in sorted(by_type.items()):
            results['by_type'][mig_type] = {
                'records': records,
                'stats': self._analyze_group(records)
            }
        
        return results
    
    def _analyze_group(self, records: List[MigrationRecord]) -> dict:
        """Analyze a group of records."""
        durations = [r.microseconds for r in records]
        cycles = [r.clock_cycles for r in records]
        
        return {
            'durations': self.calculate_stats(durations),
            'clock_cycles': self.calculate_stats(cycles)
        }


def format_time(us: float) -> str:
    """Format microseconds in appropriate units."""
    if us < 1:
        return f"{us*1000:.3f} ns"
    elif us < 1000:
        return f"{us:.3f} us"
    elif us < 1000000:
        return f"{us/1000:.3f} ms"
    else:
        return f"{us/1000000:.3f} s"


def print_report(results: dict) -> None:
    """Print formatted analysis report."""
    print("=" * 80)
    print("MIGRATION DURATION ANALYSIS")
    print("=" * 80)
    
    if 'error' in results:
        print(f"\nERROR: {results['error']}")
        return
    
    # Header info
    print(f"\nTotal migration records found: {results['total_records']}")
    if results['pl_frequency']:
        print(f"PL Frequency: {results['pl_frequency']:,} Hz ({results['pl_frequency']/1e6:.2f} MHz)")
    
    # Overall statistics
    overall = results['overall']
    print("\n" + "-" * 80)
    print("OVERALL STATISTICS (All Migrations)")
    print("-" * 80)
    _print_stats_group(overall)
    
    # By type
    if len(results['by_type']) > 1:
        print("\n" + "-" * 80)
        print("BREAKDOWN BY MIGRATION TYPE")
        print("-" * 80)
        
        for mig_type, data in results['by_type'].items():
            print(f"\n>>> {mig_type.upper()} ({len(data['records'])} records)")
            _print_stats_group(data['stats'], indent="  ")
    
    # Raw data table
    print("\n" + "-" * 80)
    print("RAW DATA")
    print("-" * 80)
    print(f"{'#':>4} | {'Type':>20} | {'Clock Cycles':>12} | {'Duration (us)':>14} | {'Duration':>12}")
    print("-" * 80)
    
    # Reconstruct ordered list with types
    all_with_types = []
    for mig_type, data in results['by_type'].items():
        for r in data['records']:
            all_with_types.append((r, mig_type))
    
    # Sort by line number to maintain original order
    all_with_types.sort(key=lambda x: x[0].line_number)
    
    for i, (record, mig_type) in enumerate(all_with_types, 1):
        print(f"{i:>4} | {mig_type:>20} | {record.clock_cycles:>12,} | "
              f"{record.microseconds:>14.3f} | {format_time(record.microseconds):>12}")


def _print_stats_group(stats: dict, indent: str = "") -> None:
    """Print a statistics group."""
    d = stats['durations']
    c = stats['clock_cycles']
    
    print(f"{indent}Time-based statistics:")
    print(f"{indent}  Count:        {d['count']}")
    print(f"{indent}  Total:        {format_time(d['total_us'])}")
    print(f"{indent}  Mean:         {format_time(d['mean_us'])}")
    print(f"{indent}  Median:       {format_time(d['median_us'])}")
    print(f"{indent}  Min:          {format_time(d['min_us'])}")
    print(f"{indent}  Max:          {format_time(d['max_us'])}")
    print(f"{indent}  Std Dev:      {d['std_dev_us']:.3f} us")
    print(f"{indent}  P95:          {format_time(d['p95_us'])}")
    if d['count'] >= 100:
        print(f"{indent}  P99:          {format_time(d['p99_us'])}")
    
    print(f"{indent}Clock cycle statistics:")
    print(f"{indent}  Mean:         {c['mean_us']:,.1f} cycles")
    print(f"{indent}  Range:        {c['min_us']:,} - {c['max_us']:,}")


def main():
    parser = MigrationLogParser()
    
    if len(sys.argv) > 1:
        # File mode
        filepath = sys.argv[1]
        try:
            parser.parse_file(filepath)
        except FileNotFoundError:
            print(f"Error: File not found: {filepath}")
            sys.exit(1)
        except Exception as e:
            print(f"Error reading file: {e}")
            sys.exit(1)
    else:
        # Stdin mode
        parser.parse_stdin()
    
    results = parser.analyze()
    print_report(results)
    
    # Simple summary output for scripting
    print("\n" + "=" * 80)
    print("QUICK SUMMARY (for parsing)")
    print("=" * 80)
    if 'overall' in results:
        mean_us = results['overall']['durations']['mean_us']
        print(f"AVERAGE_MIGRATION_DURATION_US={mean_us:.6f}")
        print(f"AVERAGE_MIGRATION_DURATION_MS={mean_us/1000:.6f}")
        print(f"TOTAL_MIGRATIONS={results['total_records']}")


if __name__ == '__main__':
    main()

#ifndef LOCUSTA_H_
#define LOCUSTA_H_
#include <stddef.h>
#include <stdint.h>
#include "page_migration_lib.h"

/// The base signal to use for migration
#define MIGRATION_SIGNAL SIGRTMIN
/// Signal for restarting the periodic_migration process
#define RESTART_SIGNAL SIGRTMAX

/// The signal integer payload split into the fieds it encodes
struct migration_signal_payload {
  uint8_t engine, ///< one of enum migration_modes. Default to dummy is there is no match with the enum values
      mode, /// Ignored by DUMMY and HW, one of enum migration_modes if SW
      dst_id; /// Ignored by DUMMY, one of the destination ids otherwise
};

/// A union that encodes the payload of a migration signal
union migration_signal_value {
    void *sival_ptr; /// The raw value, expressed as a pointer.
    struct migration_signal_payload payload; /// The decoded fields.
};

/** @brief installs a signal handler to trigger a heap migration.
 *  @param[in] source The source address for memory to migrate.
 *  @param[in] offset The migration offset;
 *  @param[in] size The size (in pages) of the memory area to migrate.
 *  @param[in] verbose The amount of logs to print (0 print only errors).
 *  @returns 0 on success, <0 on failure.
 *  @details
 *  If offset is not NULL, then a premigration to the selected memory location
 * is triggered.
 */
int setup_migration(void *source, size_t offset, size_t size,int verbose);

/// Disables the migration handler
void destroy_migration_handler(void);

/// Sync with the periodic migration tool, ensuring migrations start after setup
/// is done (requires periodic_migration to start before benchmark with -w flag)
int start_periodic_migration_tool(void);

/* @brief Print migrations desitnations
 * @param[in] The array with the migration_dst structs
 * @param[in] The size of the dsts array
 */
void print_destinations(struct migration_dst *dsts,
                                      size_t count);

#endif // LOCUSTA_H_

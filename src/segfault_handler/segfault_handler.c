#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <signal.h>
#include <execinfo.h>
#include <unistd.h>
#include <string.h>
#include <errno.h>
#include <sys/wait.h>
#include <dlfcn.h>
#include "segfault_handler.h"
#include "at_intf_user.h"
#include "locusta.h"

#define MAX_STACK_FRAMES 64
#define MAX_FUNC_NAME 256

static int at_intf_fd=-1;
static void query_at_intf(void *ptr,void *ptr_to_check) {
    struct at_packet ptr_packet = {
        .request = {
            .vaddr = (uint64_t )ptr,
            .write = (__u8) 1,
        },
    }, ptr_to_check_packet = {
        .request = {
            .vaddr = (uint64_t )ptr_to_check,
            .write = (__u8) 1,
        },
    };
		if (ptr_to_check != NULL && ptr == ptr_to_check) {
				return;
		}
		if (ioctl(at_intf_fd, AT_INTF_IOC_TRANSLATE, &ptr_packet) < 0) {
				perror("Cannot do at_intf ioctl for ptr");
		}
		if (ptr_to_check != NULL) {
				if (ioctl(at_intf_fd, AT_INTF_IOC_TRANSLATE, &ptr_to_check_packet) < 0) {
						perror("Cannot do at_intf ioctl for ptr_to_check");
				}
		}
		if (ptr_to_check != NULL) {
				if(!ptr_to_check_packet.response.check.aborted) {
                                  fprintf(stderr,
                                          "AT_INTF: ptr_to_check (%p) != ptr "
                                          "(%p)!\n ptr translates to 0x%llx\n "
                                          "ptr_to_check translates to %llx\n",
                                          ptr_to_check,ptr,ptr_packet.response.success.pa_pfn,ptr_to_check_packet.response.success.pa_pfn);
				} else {
						fprintf(stderr,"ERROR: AT_INTF failed to translate ptr_to_check %p\n",ptr_to_check);
				}
		} else {
				if (!ptr_packet.response.check.aborted) {
						fprintf(stderr,"AT_INTF:ptr %p translates to 0x%llx\n",ptr,ptr_packet.response.success.pa_pfn);
				} else {
						fprintf(stderr,"ERROR: AT_INTF failed to translate ptr %p\n",ptr);
				}
		}
}


// Function to get base address of the main executable
void* get_base_address(void) {
    FILE *fp;
    char line[256];
    void *base_addr = NULL;
    
    fp = fopen("/proc/self/maps", "r");
    if (fp == NULL) {
        return NULL;
    }
    
    // Read the first line which should be the main executable
    if (fgets(line, sizeof(line), fp)) {
        char *dash = strchr(line, '-');
        if (dash) {
            *dash = '\0';
            base_addr = (void*)strtoul(line, NULL, 16);
        }
    }
    
    fclose(fp);
    return base_addr;
}

// Function to execute addr2line and get source info
void print_source_info(void *addr, const char *program_name) {
    char addr_str[32];
    char command[512];
    FILE *fp;
    char line[256];
    
    // Get the base address of the main executable
    void *base_addr = get_base_address();
    void *relative_addr = addr;
    
    // If we have a base address, calculate the relative offset
    if (base_addr != NULL) {
        // For PIE (Position Independent Executable), we need to subtract base address
        relative_addr = (void*)((char*)addr - (char*)base_addr);
    }
    
    // Convert address to string
    snprintf(addr_str, sizeof(addr_str), "%p", relative_addr);
    
    // Create addr2line command
    snprintf(command, sizeof(command), "addr2line -e %s -f -C %s 2>/dev/null", 
             program_name, addr_str);
    
    fp = popen(command, "r");
    if (fp != NULL) {
        // Read function name
        if (fgets(line, sizeof(line), fp)) {
            // Remove newline
            line[strcspn(line, "\n")] = 0;
            if (strcmp(line, "??") != 0) {
                printf("    Function: %s\n", line);
            }
        }
        
        // Read file:line
        if (fgets(line, sizeof(line), fp)) {
            line[strcspn(line, "\n")] = 0;
            if (strcmp(line, "??:0") != 0 && strcmp(line, "??:?") != 0) {
                printf("    Source: %s\n", line);
            }
        }
        pclose(fp);
    }
}

// Alternative method using dladdr for better symbol resolution
void print_symbol_info(void *addr) {
    Dl_info info;
    if (dladdr(addr, &info)) {
        printf("    Module: %s\n", info.dli_fname ? info.dli_fname : "unknown");
        if (info.dli_sname) {
            printf("    Symbol: %s\n", info.dli_sname);
            if (info.dli_saddr) {
                printf("    Offset: +%ld\n", (long)((char*)addr - (char*)info.dli_saddr));
            }
        }
    }
}

// Signal handler for SIGSEGV
void segfault_handler(int sig, siginfo_t *si, void *unused) {
    void *array[MAX_STACK_FRAMES];
    size_t size;
    char **strings;
    size_t i;
    
    printf("\n=== SEGMENTATION FAULT DETECTED AT ===\n");
    printf("\n FAULTY ADDR %p \n",si->si_addr);
    sleep(1);
    printf("\n PRESS A KEY TO TRANSLATE THE ADDR \n");
    //getchar();
	//query_at_intf(si->si_addr,NULL);
    printf(" YOU SPIN ME ROUND ROUND BABY ROUND ROUND\n");
    while(1){};
    return;
    printf("Signal: %d (%s)\n", sig, strsignal(sig));
    printf("Fault address: %p\n", si->si_addr);
    
    switch(si->si_code) {
        case SEGV_MAPERR:
            printf("Cause: Address not mapped to object\n");
            break;
        case SEGV_ACCERR:
            printf("Cause: Invalid permissions for mapped object\n");
            break;
        default:
            printf("Cause: Unknown (%d)\n", si->si_code);
    }
    
    printf("\n=== STACK TRACE ===\n");
    
    // Get stack trace
    size = backtrace(array, MAX_STACK_FRAMES);
    strings = backtrace_symbols(array, size);
    
    if (strings == NULL) {
        printf("Failed to get stack trace symbols\n");
        exit(EXIT_FAILURE);
    }
    
    printf("Stack trace (%zd frames):\n", size);
    
    // Get program name for addr2line
    char program_name[256];
    ssize_t len = readlink("/proc/self/exe", program_name, sizeof(program_name) - 1);
    if (len != -1) {
        program_name[len] = '\0';
    } else {
        strcpy(program_name, "unknown");
    }
    
    // Print each frame
    for (i = 0; i < size; i++) {
        printf("\n[%zd] %s\n", i, strings[i]);
        printf("    Raw address: %p\n", array[i]);
        
        // Try to get source line information using addr2line
        if (strcmp(program_name, "unknown") != 0) {
            print_source_info(array[i], program_name);
        }
        
        // Also try dladdr for additional symbol information
        print_symbol_info(array[i]);
    }
    
    free(strings);
    
    printf("\n=== MEMORY MAPPING INFO ===\n");
    printf("Base address: %p\n", get_base_address());
    
    // Show memory maps for debugging
    system("echo 'Memory maps:'; head -5 /proc/self/maps");
    
    printf("\n=== END STACK TRACE ===\n");
    printf("Program terminated due to segmentation fault.\n");
    
    // Restore default handler and re-raise signal
    signal(SIGSEGV, SIG_DFL);
    raise(SIGSEGV);
}

// Function to install the signal handler
void install_segfault_handler(void) {
    struct sigaction sa;

   at_intf_fd = open("/dev/" AT_INTF_DEV_FILENAME, O_RDWR);
    if (at_intf_fd < 0) {
        perror("Cannot open at at_intf device!");
        exit(-1);
    }
    memset(&sa, 0, sizeof(sa));
    sigemptyset(&sa.sa_mask);
    sigaddset(&sa.sa_mask,MIGRATION_SIGNAL);
    sa.sa_flags = SA_SIGINFO;
    sa.sa_sigaction = segfault_handler;
    
    if (sigaction(SIGSEGV, &sa, NULL) == -1) {
        perror("sigaction");
        exit(EXIT_FAILURE);
    }
    
    printf("Segmentation fault handler installed.\n");
    // printf("Base address of executable: %p\n", get_base_address());
}

// // Example functions to demonstrate usage
// void problematic_function3(void) {
//     int *p = NULL;
//     printf("About to dereference NULL pointer...\n");
//     *p = 42; // This will cause segfault
// }

// void problematic_function2(void) {
//     problematic_function3();
// }

// void problematic_function1(void) {
//     problematic_function2();
// }

// // Main function demonstrating usage
// int main(void) {
//     // Install the signal handler
//     install_segfault_handler();
    
//     printf("Program started. Signal handler is active.\n");
    
//     // Uncomment the line below to test the segfault handler
//     problematic_function1();
    
//     printf("Program completed successfully.\n");
//     return 0;
// }

/*
COMPILATION INSTRUCTIONS:
To compile with debug information and proper linking:

gcc -g -rdynamic -ldl -o your_program your_program.c

Flags explanation:
-g: Include debugging information
-rdynamic: Export all symbols for backtrace_symbols()
-ldl: Link with libdl for dladdr() function

ALTERNATIVE COMPILATION for better addr2line results:
gcc -g -rdynamic -ldl -no-pie -o your_program your_program.c

The -no-pie flag disables Position Independent Executable, making addresses
more predictable for addr2line.

USAGE:
1. Replace the main() function with your actual program code
2. Call install_segfault_handler() at the start of your main()
3. When a segfault occurs, you'll see detailed stack trace with source lines

KEY IMPROVEMENTS:
- Calculates base address from /proc/self/maps
- Handles PIE (Position Independent Executable) binaries
- Uses dladdr() for additional symbol information
- Shows memory mapping info for debugging
- Better error handling for addr2line output

REQUIREMENTS:
- Linux system (uses GNU-specific functions)
- addr2line utility (usually installed with binutils)
- Debug symbols in the binary (-g flag)
- libdl for dladdr() function

NOTES:
- The handler now correctly handles relative vs absolute addresses
- Works with both PIE and non-PIE executables
- Provides multiple sources of symbol information
- Shows base address and memory maps for debugging
*/

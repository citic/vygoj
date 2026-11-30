#include <stdio.h>

int main(void) {
  int* volatile pointer = NULL;
  *pointer = 1;
  puts("ok");
  return 0;
}

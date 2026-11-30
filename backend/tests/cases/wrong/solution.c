#include <stdio.h>

int main(void) {
  long first = 0, second = 0;
  if (scanf("%ld %ld", &first, &second) == 2) {
    printf("%ld\n", first + second + 1);
  }
  return 0;
}
